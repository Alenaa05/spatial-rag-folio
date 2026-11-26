"""Interactive frontend for testing the spatial financial RAG pipeline."""

import json
import hashlib
from html import escape
import os
import pickle
import re
import sys
import threading
import sqlite3
from contextlib import closing

import pandas as pd
import streamlit as st

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(BASE, ".."))
sys.path.insert(0, BASE)
DATA_DIR = os.path.join(ROOT, "data")
OUT_DIR = os.path.join(ROOT, "output")
SAMPLE_PDF = os.path.join(OUT_DIR, "pdf", "spatial_rag_dummy_financial_report.pdf")
INDEX_MANIFEST = os.path.join(OUT_DIR, "index_manifest.json")
NEW_QUESTION_DIR = os.path.join(OUT_DIR, "report_questions")
if not os.path.exists(os.path.join(NEW_QUESTION_DIR, "question_results.json")):
    NEW_QUESTION_DIR = os.path.join(OUT_DIR, "new_20_questions")
os.makedirs(DATA_DIR, exist_ok=True)

from agents import Orchestrator  # noqa: E402
import index_store
from source_checks import effective_unit

st.set_page_config(page_title="Folio · Financial reports", page_icon="◧", layout="wide")
with open(os.path.join(BASE, "ui.css"), encoding="utf-8") as style:
    st.markdown(f"<style>{style.read()}</style>", unsafe_allow_html=True)


def discover_pdfs():
    found = {}
    for root, _, files in os.walk(DATA_DIR):
        for name in sorted(files):
            if name.lower().endswith(".pdf"):
                path = os.path.abspath(os.path.join(root, name))
                found[os.path.relpath(path, DATA_DIR).replace("\\", "/")] = path
    return dict(sorted(found.items()))


def safe_upload_name(name):
    return os.path.basename(name.replace("\\", "/"))


def friendly_pdf_label(relative_path):
    """Human-readable labels for the document picker."""
    if os.path.basename(relative_path).lower() == "ael fy26.pdf":
        return "Adani Enterprises annual report 2025–26"
    if relative_path.startswith("uploads/"):
        parts = relative_path.split("/")
        return f"{os.path.basename(relative_path)} (upload {parts[1][:8]})"
    name = os.path.basename(relative_path).lower()
    labels = {
        "novatech_annual_report_fy2024.pdf": "Practice report - NovaTech",
        "infosys_ar_2024.pdf": "Infosys annual report 2023-24",
        "tcs_ar_2024.pdf": "TCS annual report 2023-24",
        "wipro_ar_2024.pdf": "Wipro annual report 2023-24",
        "hcltech_ar_2024.pdf": "HCLTech annual report 2023-24",
        "hdfc_bank_ar_2024.pdf": "HDFC Bank annual report 2023-24",
    }
    return labels.get(name, os.path.basename(relative_path))


def index_stamp():
    try:
        record = index_store.manifest(OUT_DIR)
        hashes = tuple(index_store.digest(r["path"]) for r in record["sources"].values())
        if hashes != tuple(r["sha256"] for r in record["sources"].values()):
            return None
        return (record["generation"], hashes)
    except (OSError, ValueError, KeyError):
        return None


@st.cache_resource(show_spinner=False)
def load_chunks(stamp):
    """Load one complete snapshot, verified before caching."""
    if stamp is None:
        return []
    try:
        return index_store.load(OUT_DIR)[3]
    except (OSError, ValueError, KeyError):
        return []


@st.cache_resource(show_spinner=False)
def get_orchestrator(stamp):
    """Reuse MiniLM, FAISS and per-document vector caches."""
    orchestrator = Orchestrator(chunks=load_chunks(stamp))
    threading.Thread(target=orchestrator.warm_up, daemon=True,
                     name="spatial-rag-warmup").start()
    return orchestrator


def read_index_manifest():
    if not os.path.exists(INDEX_MANIFEST):
        return []
    try:
        with open(INDEX_MANIFEST, encoding="utf-8") as stream:
            return json.load(stream).get("documents", [])
    except (OSError, ValueError):
        return []


@st.cache_data(show_spinner=False, max_entries=20)
def render_page_with_bbox(source_path, source_sha256, page_no, bbox, zoom=1.7):
    import pymupdf
    from PIL import Image, ImageDraw
    if index_store.digest(source_path) != source_sha256:
        raise ValueError("Source changed after preparation.")
    with pymupdf.open(source_path) as document:
        page = document[page_no - 1]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    draw = ImageDraw.Draw(image)
    x0, top, x1, bottom = [value * zoom for value in bbox]
    draw.rectangle([x0 - 4, top - 4, x1 + 4, bottom + 4],
                   outline=(217, 72, 65), width=6)
    return image


def table_as_dataframe(chunks, citation):
    cells = [chunk for chunk in chunks
             if chunk.get("type") == "table_cell"
             and chunk.get("doc") == citation["doc"]
             and chunk.get("table_id") == citation["table_id"]]
    # Preserve duplicate labels, page boundaries and reporting versions.
    return pd.DataFrame([{ "Page": c["page"], "Row": c["row_label"],
                           "Column": c["col_label"], "Value": c["value"],
                           "Unit": effective_unit(c) } for c in cells]) if cells else None


def friendly_refusal_reason(reason):
    """Translate internal safety messages into ordinary language."""
    reason = reason or ""
    if "second PDF parser" in reason:
        return "The source value could not be confirmed by the second PDF reader."
    if "calculation" in reason:
        return "This question needs a calculation that this version cannot check safely."
    if "subject not found" in reason:
        return "I could not find a table about that topic in the prepared report."
    if "requested period" in reason:
        return "I could not find that year or quarter in the supporting table."
    if "no supporting table cell" in reason:
        return "I could not find a trustworthy table value for this question."
    if "top relevance" in reason:
        return "The closest result was not similar enough to your question."
    if "multiple reports" in reason:
        return "More than one report is ready. Please include the company name, such as Infosys or TCS."
    if "percentage cell" in reason or "mixed facts" in reason:
        return "The closest table cell mixes different kinds of values, so it was rejected."
    return "I could not find enough evidence in the report to answer safely."


def build_corpus(paths, labels):
    if len(paths) != 1 or len(labels) != 1:
        raise ValueError("Select exactly one report.")
    trace = Orchestrator().build(paths)
    st.session_state["build_trace"] = trace
    st.session_state.pop("qa_result", None)
    # A rebuild replaces meta.pkl/index.faiss. Do not retain objects backed
    # by the old files.
    load_chunks.clear()
    get_orchestrator.clear()
    render_page_with_bbox.clear()
    return trace


st.markdown('<div class="eyebrow">The report workspace</div>', unsafe_allow_html=True)
st.title("Good questions. Clear sources.")
st.markdown('<div class="intro">Explore the numbers in your financial reports. Ask a question, get a table value, and see exactly where it came from.</div>', unsafe_allow_html=True)

indexed_docs = read_index_manifest()
current_index_stamp = index_stamp()
if st.session_state.get("answer_index_stamp") != current_index_stamp:
    st.session_state.pop("qa_result", None)
    st.session_state["answer_index_stamp"] = current_index_stamp
chunks = load_chunks(current_index_stamp)
orchestrator = get_orchestrator(current_index_stamp) if chunks else None
index_ready = bool(len(indexed_docs) == 1 and chunks and
                   {chunk.get("doc") for chunk in chunks} ==
                   {os.path.basename(indexed_docs[0])} and
                   current_index_stamp is not None)

with st.sidebar:
    st.markdown('<div class="brand"><span class="brand-mark">f.</span> folio</div>', unsafe_allow_html=True)
    st.caption("A closer look at the numbers.")
    st.divider()
    st.header("Your documents")
    st.caption("Choose a report below, or add your own PDF.")
    if os.path.exists(SAMPLE_PDF):
        with open(SAMPLE_PDF, "rb") as stream:
            st.download_button("Download practice PDF", stream,
                               file_name=os.path.basename(SAMPLE_PDF),
                               mime="application/pdf", width="stretch")
    uploaded = st.file_uploader("Add a report", type=["pdf"],
                                help="Only PDF files are accepted. Your file stays on this computer.")
    if uploaded and st.button("Save this PDF", width="stretch"):
        name = safe_upload_name(uploaded.name)
        payload = uploaded.getvalue()
        if not name or not payload.startswith(b"%PDF-"):
            st.error("The uploaded file is not a valid PDF.")
        else:
            upload_dir = os.path.join(DATA_DIR, "uploads", hashlib.sha256(payload).hexdigest())
            os.makedirs(upload_dir, exist_ok=True)
            destination = os.path.abspath(os.path.join(upload_dir, name))
            if os.path.commonpath([DATA_DIR, destination]) != DATA_DIR:
                st.error("Unsafe filename rejected.")
            else:
                with open(destination, "wb") as stream:
                    stream.write(payload)
                st.session_state["report_selection"] = os.path.relpath(destination, DATA_DIR).replace("\\", "/")
                st.session_state.pop("qa_result", None)
                render_page_with_bbox.clear()
                st.success(f"Saved: {name}")
                st.rerun()

    st.divider()
    st.header("Active report")
    pdf_map = discover_pdfs()
    choices = list(pdf_map)
    # Reopen the prepared report; prefer TCS for a new installation.
    default = [item for item in indexed_docs if item in choices]
    if not default:
        default = [item for item in choices if "tcs_ar_2024" in item.lower()][:1]
    selected_report = st.selectbox("Choose a report", choices,
                              index=choices.index(default[0]) if default else 0,
                              key="report_selection",
                              format_func=friendly_pdf_label,
                              help="Start with one report. Large annual reports may take several minutes.")
    selected = [selected_report] if selected_report else []
    if selected_report:
        with open(pdf_map[selected_report], "rb") as pdf_stream:
            st.download_button("Download selected PDF", pdf_stream,
                               file_name=os.path.basename(selected_report), mime="application/pdf")
    selection_matches_index = len(indexed_docs) == 1 and selected == indexed_docs
    st.caption("Preparing another report replaces the active report.")
    if index_ready and not selection_matches_index:
        st.warning("Your selection has changed. Click Prepare selected report before asking a question.")
    if st.button("Prepare selected report", type="primary",
                 disabled=not selected, width="stretch"):
        with st.spinner("Reading tables and checking their page locations. Please wait..."):
            try:
                build_corpus([pdf_map[item] for item in selected], selected)
            except Exception as exc:
                st.error(f"Preparation failed: {exc}")
                st.stop()
        st.success("Your report is ready for questions")
        st.rerun()

    st.divider()
    st.caption("PREPARATION STATUS")
    if index_ready:
        st.success("Report prepared")
        for name in indexed_docs:
            st.caption(f"✓ {friendly_pdf_label(name)}")
    else:
        st.caption("No prepared report yet.")

ready_to_ask = index_ready and selection_matches_index
if not ready_to_ask:
    # Do not display results made from a previously prepared selection.
    st.session_state.pop("qa_result", None)
    st.session_state.pop("comparison", None)

table_keys = {(chunk.get("doc"), chunk.get("table_id")) for chunk in chunks
              if chunk.get("type") == "table_cell"}
confirmed = sum(chunk.get("xval") is True for chunk in chunks
                if chunk.get("type") == "table_cell")
active_label = friendly_pdf_label(selected_report) if selected_report else "Choose your first report"
status = "● Ready to explore" if ready_to_ask else "Preparation needed"
pill_class = "status-pill" if ready_to_ask else "status-pill status-pending"
st.markdown(f'<div class="report-strip"><div><div class="report-label">Selected report</div><div class="report-name">{escape(active_label)}</div></div><span class="{pill_class}">{status}</span></div>', unsafe_allow_html=True)
if not ready_to_ask:
    st.info("Choose a report in the sidebar and select Prepare selected report to get started.")

tabs = st.tabs(["Ask & explore", "Report overview", "Risk mentions", "Quality checks"])

with tabs[0]:
    st.subheader("What would you like to know?")
    st.caption("Ask for a specific number and year. Every answer comes with a source you can inspect.")
    practice_active = any("novatech" in name.lower() for name in indexed_docs)
    hdfc_active = any("hdfc_bank" in name.lower() for name in indexed_docs)
    infosys_active = any("infosys" in name.lower() for name in indexed_docs)
    tcs_active = any("tcs" in name.lower() for name in indexed_docs)
    if practice_active:
        presets = ["Custom question",
                   "What was revenue from North America in FY2024?",
                   "What was operating income in FY2024?",
                   "What was total debt in FY2024?",
                   "What was Q4 revenue in FY2023?",
                   "What is Cloud plus Industrial Automation revenue combined in FY2024?"]
    elif hdfc_active:
        presets = ["Custom question",
                   "What was overseas total revenue in FY2024?",
                   "What was HDFC Bank profit after tax in FY2024?",
                   "What were total deposits in FY2024?",
                   "What were total advances in FY2024?",
                   "What was the capital adequacy ratio?",
                   "How many total employees did HDFC Bank have in FY2024?"]
    elif infosys_active or tcs_active:
        presets = ["Custom question"]
        if infosys_active:
            presets += [
                "What was Infosys standalone revenue from operations in FY2024?",
                "What was Infosys standalone operating profit in FY2024?",
                "What was Infosys consolidated revenue from operations in FY2024?",
                "What was Infosys consolidated profit for the year in FY2024?",
            ]
        if tcs_active:
            presets += [
                "What was TCS total revenue from operations in FY2024?",
                "What was TCS standalone revenue from operations in FY2024?",
                "What was TCS reported profit after tax attributable to shareholders in FY2024?",
                "What was TCS headcount including subsidiaries in FY2024?",
            ]
    else:
        presets = ["Custom question"]
        if ready_to_ask:
            st.caption("Type a question about your selected report below.")
    checked_path = os.path.join(NEW_QUESTION_DIR, "question_results.json")
    if ready_to_ask and os.path.exists(checked_path):
        with open(checked_path, encoding="utf-8") as stream:
            checked = json.load(stream)
        active_hash = chunks[0].get("source_sha256")
        matching = [r for r in checked if r["pdf"] == os.path.basename(selected_report)
                    and r.get("source_sha256") == active_hash and not r.get("unsupported")]
        tested_presets = [r["question"] for r in matching]
        if tested_presets:
            presets = ["Custom question", *tested_presets]
            passed = sum(r["outcome"] == "PASS" for r in matching)
            st.caption(f"{len(matching)} saved questions · {passed} passed the source checks. See Quality checks for all outcomes.")
            question_text = "\n".join(f"{i}. {q}" for i, q in enumerate(tested_presets, 1))
            st.download_button("Download these questions", question_text,
                               file_name=os.path.splitext(os.path.basename(selected_report))[0] + "_20_questions.txt",
                               mime="text/plain")

    # Reset draft and answer together when the selected document changes.
    if st.session_state.get("draft_report") != selected_report:
        st.session_state["draft_report"] = selected_report
        st.session_state["question_draft"] = ""
        st.session_state["question_example"] = "Custom question"
    if st.session_state.get("question_example") not in presets:
        st.session_state["question_example"] = "Custom question"

    def use_example():
        example = st.session_state["question_example"]
        st.session_state["question_draft"] = "" if example == "Custom question" else example

    st.selectbox("Try a question from this report", presets, key="question_example",
                 on_change=use_example, disabled=not ready_to_ask,
                 help="Selecting an example fills the question field. You can edit it before asking.")
    with st.form("question_form"):
        question = st.text_input("Your question", key="question_draft",
                                disabled=not ready_to_ask,
                                placeholder="What was total revenue in FY2024?")
        st.caption("Tip: include standalone or consolidated if the report contains both.")
        submitted = st.form_submit_button("Find answer →", type="primary",
                                          disabled=not ready_to_ask)
    if submitted:
        if not question.strip():
            st.warning("Add a question first, or choose an example above.")
        else:
            st.session_state.pop("qa_result", None)
            with st.spinner("Finding the table and checking its source…"):
                try:
                    st.session_state["qa_result"] = orchestrator.ask(
                        question.strip(), doc_filter=os.path.basename(selected_report), strict=True,
                        expected_generation=current_index_stamp[0])
                except Exception:
                    st.error("The report could not be checked. Prepare it again, then retry your question.")

    output = st.session_state.get("qa_result")
    if output:
        result = output["result"]
        left, right = st.columns([2, 1])
        with left:
            if result["status"] == "VERIFIED":
                st.markdown(f'<div class="answer-card"><div class="answer-label">✓ Source-verified answer</div><div class="answer-text">{escape(str(result["answer"]))}</div></div>', unsafe_allow_html=True)
                citation = result["citation"]
                source_layout = {"visual_kpi": "Visual highlight", "spatial_borderless": "Borderless table"}.get(citation.get("extraction_method"))
                if source_layout:
                    st.caption(f"Source layout: {source_layout} · checked against the original PDF.")
                shown_column = citation.get("column_display") or citation["column"]
                st.caption(f"Unit: {citation.get('unit') or 'not established; value quoted as printed'}")
                st.markdown(
                    f"**Where this came from:** `{citation['doc']}`, page **{citation['page']}**, "
                    f"row **{citation['row']}**, column **{shown_column}**")
                if citation.get("column_page", citation["page"]) != citation["page"]:
                    st.caption(f"This table continues from page {citation['column_page']}, where the column header is printed.")
            else:
                st.warning(friendly_refusal_reason(result.get("reason")))
                st.caption("Try naming the exact metric, year, and reporting basis shown in the report.")
        with right:
            st.caption("Source checks confirm the quoted cell and labels. Retrieval scores are not a probability that an answer is correct.")
        st.download_button("Download answer details",
                           json.dumps(output, indent=2, default=str),
                           file_name="spatial_rag_result.json",
                           mime="application/json")
        if result["status"] == "VERIFIED":
            citation = result["citation"]
            cited_frame = table_as_dataframe(chunks, citation)
            page_col, table_col = st.columns(2)
            with page_col:
                st.subheader("See the source page")
                st.caption("The red box shows the source cell used for the answer.")
                try:
                    st.image(render_page_with_bbox(citation["source_path"], citation["source_sha256"],
                                                   citation["page"], citation.get("cell_bbox") or citation["table_bbox"]),
                             width="stretch")
                except Exception as exc:
                    st.warning(f"Page preview unavailable: {exc}")
            with table_col:
                st.subheader("Table used for the answer")
                if cited_frame is not None:
                    st.dataframe(cited_frame, width="stretch")

                st.subheader("What this means")
                st.info("This is a quoted table value. Check the cited row, period, reporting basis, and unit on the source page.")
        with st.expander("Advanced details: checks and supporting evidence"):
            st.json(output["trace"])
            st.dataframe(pd.DataFrame(output["retrieved_cells"]),
                         width="stretch")

    else:
        st.markdown('<div class="empty-state"><strong>Your next insight starts with a question.</strong>A quoted value and its highlighted source page will appear here.</div>', unsafe_allow_html=True)

with tabs[1]:
    st.subheader("Inside your report")
    st.caption("A snapshot of the prepared document and its searchable tables.")
    metric_cols = st.columns(3)
    metric_cols[0].metric("Searchable sections", f"{len(chunks):,}")
    metric_cols[1].metric("Tables found", f"{len(table_keys):,}")
    metric_cols[2].metric("Values double-checked", f"{confirmed:,}")
    if chunks:
        frame = pd.DataFrame(chunks)
        by_doc = frame.groupby(["doc", "type"]).size().unstack(fill_value=0)
        st.bar_chart(by_doc, width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            st.write("Searchable sections by report")
            st.dataframe(by_doc, width="stretch")
        with c2:
            table_cells = frame[frame["type"] == "table_cell"]
            summary = table_cells.groupby("doc").agg(
                pages=("page", "nunique"), tables=("table_id", "nunique"),
                cells=("value", "count")).reset_index()
            st.write("Table coverage by report")
            st.dataframe(summary, width="stretch", hide_index=True)
    else:
        st.info("Prepare a report to see its document overview.")

with tabs[2]:
    st.subheader("Risk mentions")
    st.caption("Passages containing risk-related words. These are keyword matches, not an assessment of financial risk.")
    risk_terms = ["risk", "uncertain", "volatil", "threat", "exposure",
                  "litigation", "cyber", "supply chain", "concentration"]
    risks = []
    for chunk in chunks:
        if chunk.get("type") == "prose":
            hits = [term for term in risk_terms if term in chunk["text"].lower()]
            if hits:
                risks.append({"document": chunk["doc"], "page": chunk["page"],
                              "terms": ", ".join(hits), "text": chunk["text"]})
    if risks:
        search = st.text_input("Filter passages", placeholder="Search for cyber, litigation, supply chain…")
        filtered_risks = [r for r in risks if search.casefold() in r["text"].casefold()]
        st.caption(f"{len(filtered_risks):,} of {len(risks):,} passages")
        st.dataframe(pd.DataFrame(filtered_risks, columns=["page", "terms", "text", "document"]), width="stretch", hide_index=True)
    elif not chunks:
        st.info("Prepare a report to explore its risk-related passages.")
    else:
        st.info("No risk-related text was found in the prepared pages.")

with tabs[3]:
    reference_dir = os.path.join(OUT_DIR, "table_reference")
    reference_db = os.path.join(reference_dir, "tables.sqlite")
    if os.path.exists(reference_db) and os.path.exists(os.path.join(reference_dir, "manifest.json")):
        st.subheader("Table reference library")
        with open(os.path.join(reference_dir, "manifest.json"), encoding="utf-8") as stream:
            reference_manifest = json.load(stream)
        st.caption(f"{len(reference_manifest['reports'])} reports · {sum(r['cells'] for r in reference_manifest['reports']):,} saved cells · snapshot {reference_manifest['created_at'][:10]}")
        st.caption("Saved extraction from every report, including borderless tables and visual highlights. Unconfirmed cells need review against the original PDF; this library is not an independent answer key.")
        with st.expander("Search saved table data"):
            with closing(sqlite3.connect("file:" + reference_db.replace("\\", "/") + "?mode=ro", uri=True)) as db:
                documents = [r[0] for r in db.execute("SELECT DISTINCT document FROM cells ORDER BY document")]
                ref_doc = st.selectbox("Reference report", documents)
                ref_search = st.text_input("Find a row, year or value", key="reference_search")
                only_confirmed = st.checkbox("Only source-confirmed cells", value=False)
                clause = "document = ? AND (instr(lower(row_label), lower(?)) > 0 OR instr(lower(column_label), lower(?)) > 0 OR instr(value, ?) > 0)"
                params = [ref_doc, ref_search, ref_search, ref_search]
                if only_confirmed:
                    clause += " AND confirmed = 1"
                total = db.execute("SELECT COUNT(*) FROM cells WHERE " + clause, params).fetchone()[0]
                frame = pd.read_sql_query("SELECT page, table_id, row_label, column_label, value, unit, confirmed, method, evidence_json FROM cells WHERE " + clause + " ORDER BY page, table_id LIMIT 500", db, params=params)
            st.caption(f"{total:,} matching cells · showing up to 500. Page numbers refer to physical PDF pages.")
            display = frame.drop(columns="evidence_json").copy()
            display["confirmed"] = display["confirmed"].map({1: "Confirmed", 0: "Needs review"})
            display["method"] = display["method"].replace({"ruled_table": "Ruled table", "spatial_borderless": "Borderless table", "visual_kpi": "Visual highlight"})
            st.dataframe(display.rename(columns={"page": "PDF page", "table_id": "Table", "row_label": "Row", "column_label": "Column / year", "value": "Value", "unit": "Unit", "confirmed": "Source check", "method": "Layout"}), hide_index=True, width="stretch")
            st.download_button("Download displayed cells with evidence", frame.to_json(orient="records", force_ascii=False), file_name="table_reference_selection.json", mime="application/json")
            record = next(r for r in reference_manifest["reports"] if r["pdf"] == ref_doc)
            source_page = st.number_input("Original PDF page to inspect", min_value=1, max_value=record["pages"], value=1, key="reference_page_" + ref_doc)
            if st.button("Show original page"):
                import pymupdf
                archived_pdf = os.path.join(reference_dir, record["source_copy"])
                if index_store.digest(archived_pdf) != record["sha256"]:
                    st.error("Archived PDF integrity check failed. Rebuild the reference library.")
                else:
                    with pymupdf.open(archived_pdf) as pdf:
                        st.image(pdf[source_page - 1].get_pixmap(matrix=pymupdf.Matrix(1.3, 1.3)).tobytes("png"), width="stretch")
            with open(os.path.join(reference_dir, record["source_copy"]), "rb") as stream:
                st.download_button("Download archived source PDF", stream, file_name=ref_doc, mime="application/pdf")
        reference_bundle = os.path.join(reference_dir, "table_reference.zip")
        if os.path.exists(reference_bundle) and st.checkbox("Prepare full archive download", help="Includes all original PDFs, extracted cells and page text. Enable only when you need the complete offline archive."):
            with open(reference_bundle, "rb") as stream:
                st.download_button("Download complete table reference archive", stream, file_name="table_reference.zip", mime="application/zip")
    st.subheader("How answers are checked")
    with st.expander("From a report to a source-backed answer"):
        for number, title, description in [
            ("01", "Read", "Keep the report name and physical page number."),
            ("02", "Locate", "Record each table value with its row, column, and position."),
            ("03", "Cross-check", "Use a second PDF reader to confirm the extracted number."),
            ("04", "Match", "Find evidence for the metric and period in your question."),
            ("05", "Verify", "Quote the source value, or explain when it cannot be confirmed."),
        ]:
            st.markdown(f'<div class="step"><span class="step-num">{number}</span><div><b>{title}</b><br>{description}</div></div>', unsafe_allow_html=True)
        if st.session_state.get("build_trace"):
            with st.expander("Preparation diagnostics"):
                st.json(st.session_state["build_trace"])
    st.subheader("PDF test results")
    st.caption("Each outcome is saved, including refusals and answers needing review. These checks cover selected questions, not every possible question in a report.")
    audit_dir = NEW_QUESTION_DIR if os.path.exists(os.path.join(NEW_QUESTION_DIR, "question_summary.json")) else os.path.join(OUT_DIR, "full_audit")
    summary_path = os.path.join(audit_dir, "question_summary.json")
    detail_path = os.path.join(audit_dir, "question_results.json")
    if os.path.exists(summary_path) and os.path.exists(detail_path):
        with open(summary_path, encoding="utf-8") as stream:
            summary = json.load(stream)
        with open(detail_path, encoding="utf-8") as stream:
            details = json.load(stream)
        if audit_dir == NEW_QUESTION_DIR:
            st.caption("New set: 20 questions per PDF, without page hints. PASS matches the source key; REFUSED means no answer; REVIEW needs inspection and is not counted as correct.")
            question_count = len(details)
            questions_file = os.path.join(NEW_QUESTION_DIR, f"all_{question_count}_questions.txt")
            if os.path.exists(questions_file):
                with open(questions_file, encoding="utf-8") as stream:
                    st.download_button(f"Download all {question_count} questions", stream.read(),
                                       file_name=f"all_{question_count}_questions.txt", mime="text/plain")
            bundle_file = os.path.join(NEW_QUESTION_DIR, f"{question_count}_new_questions_and_results.zip")
            if os.path.exists(bundle_file):
                with open(bundle_file, "rb") as stream:
                    st.download_button("Download questions and checked results", stream.read(),
                                       file_name=f"{question_count}_new_questions_and_results.zip", mime="application/zip")
        summary_frame = pd.DataFrame(summary)
        if "company" in summary_frame:
            summary_frame = summary_frame.drop(columns="pdf")
        st.dataframe(summary_frame.rename(columns={"company": "Report", "pdf": "Report",
            "questions": "Questions", "correct": "Passed", "refused": "Refused",
            "review": "Needs review", "wrong": "Incorrect", "median_seconds": "Median seconds"}),
            hide_index=True, width="stretch")
        st.download_button("Download all questions, answer keys and results", json.dumps(details, indent=2, ensure_ascii=False),
                           file_name="pdf_question_results.json", mime="application/json")
        with st.expander("Question-by-question results"):
            st.dataframe(pd.DataFrame([{"PDF": r["pdf"], "Question": r["question"],
                "Expected": (str(r.get("expected", "Refusal")) + " " + r.get("unit", "")).strip(),
                "Outcome": r["outcome"], "App answer": r["result"].get("answer") or "",
                "Reason": r["result"].get("reason", ""), "Seconds": r["seconds"]} for r in details]),
                hide_index=True, width="stretch")
    else:
        st.info("No saved test results yet. You can still prepare a report and ask questions.")
        with st.expander("Run a local audit"):
            st.code("python code/audit_all_pdfs.py --build\npython code/make_audit_questions.py\npython code/audit_all_pdfs.py --questions output/full_audit/questions.json", language="bash")


st.markdown('<div class="workspace-footer">Folio · One report at a time. Values quoted from the source. Scanned PDFs require OCR and are not supported.</div>', unsafe_allow_html=True)
