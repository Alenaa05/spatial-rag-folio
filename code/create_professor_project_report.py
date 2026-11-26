"""Create the professor-ready Spatial RAG project handbook PDF."""

from __future__ import annotations

import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph,
    Spacer, Table, TableStyle, Flowable, NextPageTemplate, Preformatted,
    CondPageBreak,
)
from reportlab.platypus.tableofcontents import TableOfContents


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "pdf" / "spatial_rag_complete_project_handbook.pdf"
SUMMARY = json.loads((ROOT / "output/full_audit/question_summary.json").read_text(encoding="utf-8"))
BUILDS = json.loads((ROOT / "output/full_audit/build_results.json").read_text(encoding="utf-8"))
UI = json.loads((ROOT / "output/full_audit/ui_checks.json").read_text(encoding="utf-8"))


NAVY = colors.HexColor("#102A43")
BLUE = colors.HexColor("#176B87")
CYAN = colors.HexColor("#2CA6A4")
PALE = colors.HexColor("#EAF4F4")
LIGHT = colors.HexColor("#F5F7FA")
MID = colors.HexColor("#627D98")
INK = colors.HexColor("#243B53")
GREEN = colors.HexColor("#18794E")
AMBER = colors.HexColor("#A15C00")
RED = colors.HexColor("#B42318")
GRID = colors.HexColor("#D9E2EC")


def safe(text):
    return (str(text).replace("\u2013", "-").replace("\u2014", "-")
            .replace("\u2011", "-").replace("\u2192", "->")
            .replace("\u20b9", "INR ").replace("\u2022", "-")
            .replace("\u2018", "'").replace("\u2019", "'")
            .replace("\u201c", '"').replace("\u201d", '"'))


class NumberedDocTemplate(BaseDocTemplate):
    def __init__(self, filename, **kw):
        super().__init__(filename, **kw)
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height,
                      id="body", leftPadding=0, rightPadding=0,
                      topPadding=0, bottomPadding=0)
        self.addPageTemplates([
            PageTemplate(id="body", frames=[frame], onPage=self._decorate),
            PageTemplate(id="landscape", pagesize=landscape(A4),
                         frames=[Frame(18*mm, 16*mm, landscape(A4)[0]-36*mm,
                                       landscape(A4)[1]-31*mm, id="wide")],
                         onPage=self._decorate_wide),
        ])

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph):
            style = flowable.style.name
            if style in ("H1", "H2"):
                level = 0 if style == "H1" else 1
                text = flowable.getPlainText()
                key = f"h{level}-{self.seq.nextf('heading')}"
                self.canv.bookmarkPage(key)
                self.canv.addOutlineEntry(text, key, level=level, closed=False)
                self.notify("TOCEntry", (level, text, self.page, key))

    @staticmethod
    def _base_decorate(canvas, doc, width):
        if doc.page == 1:
            return
        canvas.saveState()
        canvas.setStrokeColor(GRID)
        canvas.line(doc.leftMargin, 15*mm, width-doc.rightMargin, 15*mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MID)
        canvas.drawString(doc.leftMargin, 10.5*mm, "Spatial RAG Project Handbook")
        canvas.drawRightString(width-doc.rightMargin, 10.5*mm,
                               f"Page {doc.page}")
        canvas.restoreState()

    def _decorate(self, canvas, doc):
        if doc.page == 1:
            cover(canvas, doc)
            return
        self._base_decorate(canvas, doc, A4[0])

    def _decorate_wide(self, canvas, doc):
        self._base_decorate(canvas, doc, landscape(A4)[0])


class PipelineDiagram(Flowable):
    def __init__(self, width=175*mm, height=35*mm):
        super().__init__()
        self.width, self.height = width, height

    def draw(self):
        c = self.canv
        labels = ["1. Extract", "2. Verify cells", "3. Index",
                  "4. Retrieve", "5. Quote", "6. Verify answer"]
        box_w = 25.5*mm
        gap = 4*mm
        y = 8*mm
        for i, label in enumerate(labels):
            x = i * (box_w + gap)
            c.setFillColor(PALE if i not in (1, 5) else colors.HexColor("#DFF3E8"))
            c.setStrokeColor(CYAN if i not in (1, 5) else GREEN)
            c.roundRect(x, y, box_w, 17*mm, 3*mm, fill=1, stroke=1)
            c.setFillColor(INK)
            c.setFont("Helvetica-Bold", 7.5)
            lines = label.split(" ", 1)
            c.drawCentredString(x + box_w/2, y + 10.5*mm, lines[0])
            c.setFont("Helvetica", 7.2)
            c.drawCentredString(x + box_w/2, y + 6.2*mm, lines[1])
            if i < len(labels)-1:
                ax = x + box_w
                c.setStrokeColor(MID)
                c.line(ax + 1*mm, y + 8.5*mm, ax + gap - 1*mm, y + 8.5*mm)
                c.line(ax + gap - 2.5*mm, y + 10*mm, ax + gap - 1*mm, y + 8.5*mm)
                c.line(ax + gap - 2.5*mm, y + 7*mm, ax + gap - 1*mm, y + 8.5*mm)
        c.setFont("Helvetica-Oblique", 7.2)
        c.setFillColor(MID)
        c.drawString(0, 1*mm,
                     "One PDF at a time. Every verified answer is bound to one source cell and one citation.")


class ScoreBar(Flowable):
    def __init__(self, correct, refused, wrong, total=90, width=170*mm):
        super().__init__()
        self.correct, self.refused, self.wrong, self.total = correct, refused, wrong, total
        self.width, self.height = width, 17*mm

    def draw(self):
        c = self.canv
        x, y, h = 0, 6*mm, 7*mm
        values = [(self.correct, GREEN, "Correct"), (self.refused, AMBER, "Refused"),
                  (self.wrong, RED, "Wrong")]
        pos = x
        for value, color, _ in values:
            w = self.width * value / self.total
            if w:
                c.setFillColor(color)
                c.rect(pos, y, w, h, fill=1, stroke=0)
            pos += w
        c.setStrokeColor(GRID)
        c.rect(x, y, self.width, h, fill=0, stroke=1)
        c.setFont("Helvetica", 7.5)
        pos = 0
        for value, color, label in values:
            c.setFillColor(color)
            c.rect(pos, 0, 3*mm, 3*mm, fill=1, stroke=0)
            c.setFillColor(INK)
            c.drawString(pos + 4*mm, 0, f"{label}: {value}")
            pos += 34*mm


styles = getSampleStyleSheet()
styles.add(ParagraphStyle(name="CoverTitle", parent=styles["Title"], fontName="Helvetica-Bold",
                          fontSize=29, leading=32, textColor=colors.white, alignment=TA_LEFT,
                          spaceAfter=14))
styles.add(ParagraphStyle(name="CoverSub", parent=styles["Normal"], fontName="Helvetica",
                          fontSize=12, leading=17, textColor=colors.HexColor("#D9EAF0")))
styles.add(ParagraphStyle(name="SectionTitle", parent=styles["Title"], fontName="Helvetica-Bold",
                          fontSize=28, leading=34, textColor=NAVY, alignment=TA_CENTER,
                          spaceAfter=12))
styles.add(ParagraphStyle(name="SectionSub", parent=styles["Normal"], fontName="Helvetica",
                          fontSize=13, leading=20, textColor=MID, alignment=TA_CENTER,
                          leftIndent=20*mm, rightIndent=20*mm))
styles.add(ParagraphStyle(name="H1", parent=styles["Heading1"], fontName="Helvetica-Bold",
                          fontSize=19, leading=23, textColor=NAVY, spaceBefore=8, spaceAfter=10,
                          keepWithNext=True))
styles.add(ParagraphStyle(name="H2", parent=styles["Heading2"], fontName="Helvetica-Bold",
                          fontSize=13, leading=16, textColor=BLUE, spaceBefore=11, spaceAfter=6,
                          keepWithNext=True))
styles.add(ParagraphStyle(name="H3x", parent=styles["Heading3"], fontName="Helvetica-Bold",
                          fontSize=10.5, leading=13, textColor=INK, spaceBefore=8, spaceAfter=4,
                          keepWithNext=True))
styles.add(ParagraphStyle(name="BodyX", parent=styles["BodyText"], fontName="Helvetica",
                          fontSize=9.25, leading=13.2, textColor=INK, spaceAfter=6))
styles.add(ParagraphStyle(name="Small", parent=styles["BodyText"], fontName="Helvetica",
                          fontSize=7.6, leading=10.1, textColor=INK))
styles.add(ParagraphStyle(name="Caption", parent=styles["BodyText"], fontName="Helvetica-Oblique",
                          fontSize=7.2, leading=9.5, textColor=MID, spaceAfter=6))
styles.add(ParagraphStyle(name="Callout", parent=styles["BodyText"], fontName="Helvetica",
                          fontSize=9.2, leading=13, textColor=NAVY, leftIndent=8, rightIndent=8,
                          borderColor=CYAN, borderWidth=1, borderPadding=8, backColor=PALE,
                          spaceBefore=6, spaceAfter=9))
styles.add(ParagraphStyle(name="Warning", parent=styles["BodyText"], fontName="Helvetica",
                          fontSize=9.2, leading=13, textColor=colors.HexColor("#6A3D00"),
                          borderColor=colors.HexColor("#F0B44D"), borderWidth=1,
                          borderPadding=8, backColor=colors.HexColor("#FFF7E6"),
                          spaceBefore=6, spaceAfter=9))
styles.add(ParagraphStyle(name="CodeX", fontName="Courier", fontSize=6.9, leading=9,
                          textColor=INK, backColor=LIGHT,
                          borderPadding=7, leftIndent=0, rightIndent=0, spaceBefore=4, spaceAfter=8))
styles.add(ParagraphStyle(name="TOCHeading", parent=styles["Heading2"], fontName="Helvetica",
                          fontSize=9.5, leading=12, textColor=INK, leftIndent=0, firstLineIndent=0))


def P(text, style="BodyX"):
    return Paragraph(safe(text), styles[style])


def heading(text, level=1):
    return P(text, "H1" if level == 1 else "H2" if level == 2 else "H3x")


def bullet(text):
    return Paragraph("- " + safe(text), ParagraphStyle(
        name="bullet-temp", parent=styles["BodyX"], leftIndent=11, firstLineIndent=-7,
        bulletIndent=0, spaceAfter=3))


def code(text):
    return Preformatted(safe(text).strip("\n"), styles["CodeX"])


def table(data, widths=None, header=True, font=7.5, aligns=None):
    cooked = []
    for r, row in enumerate(data):
        cooked.append([cell if isinstance(cell, Flowable) else P(str(cell), "Small") for cell in row])
    t = Table(cooked, colWidths=widths, repeatRows=1 if header else 0,
              hAlign="LEFT", splitByRow=1)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.35, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, 0), (-1, 0), NAVY if header else colors.white),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white if header else INK),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
    ]
    if aligns:
        for col, align in enumerate(aligns):
            style.append(("ALIGN", (col, 1), (col, -1), align))
    t.setStyle(TableStyle(style))
    return t


def section_page(title, number, subtitle):
    return [PageBreak(), Spacer(1, 40*mm),
            P(f"SECTION {number}", "Caption"),
            P(title, "SectionTitle"),
            P(subtitle, "SectionSub")]


def add_qa(story, question, answer):
    story.append(CondPageBreak(24*mm))
    story.append(P(question, "H3x"))
    story.append(P(answer, "BodyX"))


def cover(canvas: Canvas, doc):
    canvas.saveState()
    w, h = A4
    canvas.setFillColor(NAVY)
    canvas.rect(0, 0, w, h, fill=1, stroke=0)
    canvas.setFillColor(CYAN)
    canvas.rect(0, h-14*mm, w, 14*mm, fill=1, stroke=0)
    canvas.setFillColor(colors.HexColor("#0B4152"))
    canvas.circle(w-18*mm, h-43*mm, 42*mm, fill=1, stroke=0)
    canvas.setFillColor(colors.HexColor("#176B87"))
    canvas.circle(w-18*mm, h-43*mm, 28*mm, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 10)
    canvas.drawString(22*mm, h-35*mm, "ACADEMIC PROJECT HANDBOOK")
    canvas.setFont("Helvetica-Bold", 29)
    canvas.drawString(22*mm, h-68*mm, "Spatial RAG for")
    canvas.drawString(22*mm, h-81*mm, "Financial PDF QA")
    canvas.setFont("Helvetica", 12)
    canvas.setFillColor(colors.HexColor("#D9EAF0"))
    canvas.drawString(22*mm, h-100*mm, "A source-verified, table-aware retrieval system")
    canvas.drawString(22*mm, h-108*mm, "for annual reports")
    canvas.setStrokeColor(CYAN)
    canvas.setLineWidth(2)
    canvas.line(22*mm, h-122*mm, 102*mm, h-122*mm)
    canvas.setFont("Helvetica-Bold", 11)
    canvas.setFillColor(colors.white)
    canvas.drawString(22*mm, 66*mm, "PROJECT PRIORITIES")
    canvas.setFont("Helvetica", 10)
    for i, txt in enumerate(["Simplicity", "Fast local operation", "Source accuracy", "Precise refusal"]):
        canvas.drawString(28*mm, (55-i*8)*mm, f"{i+1}. {txt}")
    canvas.setFont("Helvetica", 8.5)
    canvas.setFillColor(colors.HexColor("#BFD7E1"))
    canvas.drawString(22*mm, 16*mm, "Professor demonstration edition | 8 October 2026")
    canvas.restoreState()


def build_story():
    story = []
    story.append(Spacer(1, 1))
    story.append(PageBreak())

    story += [heading("How to use this handbook"),
              P("This document is designed for project presentation, demonstration, and viva. Start with the one-minute explanation, show the architecture and a live answer, then use the later chapters when the professor asks for technical depth."),
              P("The report distinguishes measured facts from claims. The system is strong at extracting and verifying individual table values. It intentionally refuses unsupported prose, calculations, uncertain layouts, and ambiguous versions. Refusal protects precision but reduces coverage.", "Callout"),
              heading("One-minute explanation", 2),
              P("Annual reports contain hundreds of pages, repeated metrics, multi-year tables, standalone and consolidated statements, merged headers, units, footnotes, and similar values. Ordinary RAG can retrieve a relevant paragraph while still returning the wrong number. This project stores each financial table cell with its PDF page, table, row, column, coordinates, period, unit, and reporting scope. At query time it retrieves candidate cells, applies deterministic constraints, checks the chosen cell again with a second PDF reader, and either quotes that exact cell with a citation or refuses to answer."),
              PipelineDiagram(),
              heading("What the project is - and is not", 2),
              table([
                  ["It is", "It is not"],
                  ["A table-aware, source-verified retrieval system", "A general chatbot for every sentence in a PDF"],
                  ["A deterministic quote-and-verify pipeline", "An LLM that invents fluent answers"],
                  ["A single-report workflow with atomic index versions", "A simultaneous cross-company comparison engine"],
                  ["A conservative system that can refuse", "A guarantee of universal PDF understanding"],
              ], [82*mm, 82*mm]),
              PageBreak()]

    story.append(heading("Table of contents"))
    toc = TableOfContents()
    toc.levelStyles = [
        ParagraphStyle(name="TOC0", fontName="Helvetica-Bold", fontSize=10,
                       leading=14, leftIndent=0, textColor=NAVY, spaceBefore=5),
        ParagraphStyle(name="TOC1", fontName="Helvetica", fontSize=8.5,
                       leading=11, leftIndent=12, textColor=INK),
    ]
    story.append(toc)

    story += section_page("Problem, motivation, and goals", 1,
                          "Why ordinary PDF question answering is unreliable for financial tables.")
    story += [PageBreak(), heading("1. Problem statement"),
              P("The project answers factual questions over financial annual reports, especially questions whose answer is one value in a table. Examples include revenue, profit after tax, total assets, headcount, cash flow, and year-specific segment results."),
              P("The core problem is not merely finding a page. It is binding the user's intent to the correct row, correct period, correct reporting basis, correct unit, correct version, and correct physical source cell."),
              heading("1.1 Why naive RAG fails", 2),
              table([
                  ["Failure mode", "Example", "Consequence"],
                  ["Repeated metric", "Revenue appears in highlights, notes, and statements", "A plausible but wrong version is selected"],
                  ["Adjacent numbers", "Amount and percentage share a row", "The system quotes 100% instead of INR 109,913 crore"],
                  ["Multiple periods", "FY2024 and FY2023 are adjacent", "Correct row, wrong year"],
                  ["Scope conflict", "Standalone and consolidated statements", "Right metric from the wrong basis"],
                  ["Merged headers", "A date spans several columns", "The extracted value loses its period"],
                  ["Continuation page", "Rows continue without a repeated header", "Columns cannot be verified"],
                  ["Retrieval-only confidence", "High similarity without source checks", "Confident hallucination"],
              ], [35*mm, 64*mm, 65*mm]),
              heading("1.2 Goal", 2),
              P("Build a simple local system that returns a precise, traceable value when the evidence is strong and refuses when the evidence is insufficient."),
              heading("1.3 Design priorities", 2),
              table([
                  ["Priority", "Engineering interpretation"],
                  ["Simplicity", "One PDF at a time; deterministic stages; no API key required"],
                  ["Speed", "Local TF-IDF default, FAISS search, page filtering, cached source evidence"],
                  ["Accuracy", "Exact labels and periods plus a second PDF parser"],
                  ["Precision", "One answer, one source cell, one citation; ambiguity causes refusal"],
              ], [35*mm, 129*mm]),
              heading("1.4 Success criteria", 2),
              bullet("The selected PDF builds into a complete, integrity-checked index."),
              bullet("A supported question returns the expected value and the correct source coordinates."),
              bullet("An unsupported, ambiguous, future-year, or calculation question is refused."),
              bullet("Changing reports clears stale answers and prevents cross-document leakage."),
              bullet("Results are reported as correct, refused, or incorrect; refusals are not counted as correct.")]

    story += section_page("System architecture", 2,
                          "A small deterministic pipeline with strong provenance and refusal gates.")
    story += [PageBreak(), heading("2. End-to-end architecture"), PipelineDiagram(),
              heading("2.1 Main components", 2),
              table([
                  ["Component", "Responsibility", "Main implementation"],
                  ["Streamlit UI", "Select/upload PDF, prepare, ask, display highlighted evidence", "code/app.py"],
                  ["Parser", "Extract table cells and prose with spatial metadata", "ParserAgent in code/agents.py"],
                  ["Cross-validator", "Confirm value, row, column, and unit with PyMuPDF", "CrossValidator and source_checks.py"],
                  ["Indexer", "Encode chunks, store vectors, publish immutable generation", "IndexerAgent and index_store.py"],
                  ["Retriever", "Score candidates and preserve table consistency", "RetrieverAgent"],
                  ["Answerer", "Format one exact source cell", "AnswerAgent"],
                  ["Verifier", "Apply strict semantic and provenance gates", "VerifierAgent"],
                  ["Audit", "Build each report independently and score question outcomes", "audit_all_pdfs.py"],
              ], [31*mm, 72*mm, 61*mm]),
              heading("2.2 Why the classes are called agents", 2),
              P("The historical class names use the word Agent, but these are ordinary Python stages running sequentially in one process. They do not independently plan, call tools, or converse. This keeps the system inspectable and reproducible."),
              heading("2.3 Build-time flow", 2),
              table([
                  ["Step", "Input", "Output", "Failure behavior"],
                  ["Open source", "One PDF", "Pages and source hash", "Reject missing or unreadable input"],
                  ["Extract", "Page layout", "Cell/prose chunks", "Reject when no table cells exist"],
                  ["Cross-check", "Cell coordinates", "xval and detailed checks", "Unconfirmed cells remain unavailable for answers"],
                  ["Encode", "Chunk text", "Normalized vectors", "Use persisted TF-IDF by default"],
                  ["Publish", "Metadata + index", "Immutable generation", "Old generation remains active if build fails"],
              ], [22*mm, 39*mm, 50*mm, 53*mm]),
              heading("2.4 Query-time flow", 2),
              P("The orchestrator validates the question, parses an optional physical PDF page, loads the exact index generation, verifies source hashes, routes to one document, retrieves and reranks candidates, applies strict semantic checks, reopens the original PDF, validates the exact geometry, formats a source quote, and verifies the final answer. Any failed gate returns REFUSED."),
              P("Important invariant: the answer text and the displayed citation are produced from the same top source cell.", "Callout")]

    story += section_page("Spatial extraction", 3,
                          "How tables become atomic facts with pages, labels, units, and coordinates.")
    story += [PageBreak(), heading("3. Spatial data model"),
              P("Every usable table value becomes a table_cell chunk. The chunk carries semantic text for retrieval and geometry for verification."),
              table([
                  ["Field", "Meaning"],
                  ["doc / page", "Exact PDF filename and physical PDF page"],
                  ["table_id / table_title", "Table identity and nearby title"],
                  ["row_label / col_label", "Metric and period/header"],
                  ["value / unit", "Printed value and detected presentation unit"],
                  ["cell_bbox", "Rectangle containing the value"],
                  ["row_label_bbox", "Rectangle containing the row label"],
                  ["column_bbox / column_page", "Header rectangle and its source page"],
                  ["table_bbox", "Whole detected table rectangle"],
                  ["statement_scope", "Standalone or consolidated, when printed"],
                  ["source_sha256", "Hash binding the chunk to exact source bytes"],
                  ["xval / source_checks", "Second-reader confirmation result"],
              ], [52*mm, 112*mm]),
              heading("3.1 Bordered tables", 2),
              P("pdfplumber identifies table objects, rows, cells, and bounding boxes. The parser repairs missing cells only from words whose centers fall inside the inferred row and column band. It keeps the repaired geometry so the second reader can later verify the same region."),
              heading("3.2 Borderless financial tables", 2),
              P("Some statements have aligned text but no grid. The parser locates printed year headers and pairs numeric values by horizontal position. Merged prefixes such as 'Year ended March 31,' are retained and combined with 2024 or 2023, so the period is not lost."),
              heading("3.3 Complex layouts handled", 2),
              table([
                  ["Layout", "Handling"],
                  ["Blank label in merged row", "Carry the previous row label and its original rectangle"],
                  ["Multi-row header", "Combine date/group header with Amount or % Revenue"],
                  ["Continued table", "Reuse prior page header when geometry matches"],
                  ["Long format", "Preserve sibling attributes such as Year = FY2024"],
                  ["Inline KPI", "Split '18.8% Capital Adequacy Ratio' into value and label"],
                  ["Footnote marker", "Strip trailing markers from values/labels while keeping column version markers"],
                  ["Section label", "Attach a label such as Revenue by geography to following rows"],
              ], [46*mm, 118*mm]),
              heading("3.4 Unit detection", 2),
              P("The parser searches immediately above the table for scale words such as crore, thousand, million, or billion and for currency markers. Headcount-like rows are treated as counts. Percentage values remain distinct from amounts."),
              heading("3.5 Memory discipline", 2),
              P("After each page is processed, its pdfplumber cache is released. New chunks are annotated from their insertion point rather than repeatedly rescanning every earlier chunk. These changes reduce memory growth on 300-585 page reports.")]

    story += section_page("Retrieval and ranking", 4,
                          "Why similarity alone is insufficient, and how metadata constrains it.")
    story += [PageBreak(), heading("4. Indexing strategy"),
              P("The default backend is character n-gram TF-IDF with 3-5 character word-boundary n-grams and a maximum of 4,096 features. Vectors are normalized and stored in a FAISS inner-product index. This runs locally, requires no model download, and works well for financial row-label matching."),
              P("MiniLM remains optional through SPATIAL_RAG_BACKEND=minilm. The index manifest records the backend and, for MiniLM, an embedding fingerprint. Query time must use the exact recorded backend.", "Callout"),
              heading("4.1 Why TF-IDF is the default", 2),
              table([
                  ["Property", "TF-IDF default", "Optional MiniLM"],
                  ["Internet/API", "None", "Model package and cached weights required"],
                  ["Preparation speed", "Faster", "Slower on large reports"],
                  ["Interpretability", "High", "Lower"],
                  ["Semantic paraphrases", "Moderate", "Potentially stronger"],
                  ["Current measured suite", "Preserves all observed outcomes", "Not needed for normal demo"],
              ], [45*mm, 58*mm, 61*mm]),
              heading("4.2 Retrieval stages", 2),
              table([
                  ["Stage", "What happens"],
                  ["Document/page filter", "Limit candidates before scoring when a report or physical page is specified"],
                  ["Vector score", "Compute similarity in the persisted vector space"],
                  ["Lexical overlap", "Reward exact content words from the question"],
                  ["Field match", "Prioritize row label and column metadata over a broad title"],
                  ["Period boost", "Reward exact FY/year/quarter; penalize contradictory periods"],
                  ["Type and unit boost", "Separate amount, percentage, count, crore, million, and thousand"],
                  ["Basis/version boost", "Respect standalone, consolidated, reported, or adjusted intent"],
                  ["Table consistency", "Keep supporting cells from one best table"],
              ], [39*mm, 125*mm]),
              heading("4.3 Simplified scoring idea", 2),
              code("""
score = vector_similarity
score += row_and_column_overlap
score += table_title_overlap
score += exact_period_bonus
score += unit_and_basis_bonus
score -= contradictory_period_or_extra_qualifier_penalty
"""),
              P("The numeric weights select candidates; they do not prove correctness. Verification gates decide whether an answer may be returned.")]

    story += section_page("Verification and safety", 5,
                          "The answer must survive source, semantic, integrity, and session checks.")
    story += [PageBreak(), heading("5. Two-reader source verification"),
              P("pdfplumber extracts tables. PyMuPDF independently reads words from the original PDF. For a table cell to be answerable, the second reader must confirm four regions: the value rectangle, row-label rectangle, column-header rectangle, and unit note."),
              table([
                  ["Check", "Pass condition"],
                  ["Value", "Exactly one signed/percentage-aware numeric value matches"],
                  ["Row", "All normalized row-label words occur inside the row rectangle"],
                  ["Column", "All column-label words occur inside the header rectangle"],
                  ["Unit", "Scale and currency are printed near the table, or the value is a count/percentage"],
              ], [38*mm, 126*mm]),
              heading("5.1 Strict question constraints", 2),
              bullet("One question and one table value at a time."),
              bullet("An explicit date, year, quarter, unit, currency, or reporting basis must match the source."),
              bullet("Relative periods such as latest or previous require an explicit year."),
              bullet("Multiple different values for the same fact require more detail, typically physical PDF page and reported/adjusted basis."),
              bullet("Calculations, trends, explanations, forecasts, and conversions are refused by the current answer path."),
              heading("5.2 Numeric correctness", 2),
              P("Numeric parsing preserves sign and percent. The facts 100, -100, (100), and 100% are not treated as equivalent. The answer formatter cannot change the sign, unit, or numeric value of the source cell."),
              heading("5.3 Integrity and session safety", 2),
              table([
                  ["Risk", "Protection"],
                  ["Source PDF changes", "SHA-256 checked before and after answering"],
                  ["Metadata/vector mismatch", "Hashes and dimensions checked when loading an immutable generation"],
                  ["Failed rebuild", "Manifest changes only after the new generation is complete"],
                  ["Stale UI answer", "Answer is bound to the selected generation; selection change clears it"],
                  ["Same filename, different upload", "Uploads are stored in a content-hash directory"],
                  ["Unsafe API bypass", "strict=False is explicitly refused"],
              ], [45*mm, 119*mm]),
              heading("5.4 Refusal philosophy", 2),
              P("A refusal is not a successful answer to an answerable question. It is recorded as a coverage failure. However, when evidence is ambiguous or unverifiable, refusal is preferable to a confident wrong number.", "Warning")]

    story += section_page("Code walkthrough", 6,
                          "The important files, core algorithms, and readable excerpts.")
    story += [PageBreak(), heading("6. Repository map"),
              code("""
spatial_rag_project_code/
|-- code/
|   |-- agents.py              # extraction, retrieval, answer, verification
|   |-- source_checks.py       # spatial and semantic source checks
|   |-- index_store.py         # atomic immutable index generations
|   |-- app.py                 # Streamlit interface
|   |-- evaluation.py          # metrics and bootstrap confidence intervals
|   |-- audit_all_pdfs.py      # per-PDF build and question audit
|   |-- production_audit.py    # known real-report financial questions
|   `-- test_*.py              # unit, integration, safety, data tests
|-- data/                      # practice PDF and real annual reports
|-- output/                    # indexes, audit evidence, reports
|-- requirements.txt           # default local installation
|-- requirements-neural.txt    # optional MiniLM installation
|-- SETUP_AND_RUN.bat          # first-time Windows launcher
`-- RUN_DEMO.bat               # later launches
"""),
              heading("6.1 Parser output", 2),
              code("""
{
  "type": "table_cell",
  "doc": "tcs_ar_2024.pdf",
  "page": 89,
  "row_label": "Total revenue from operations",
  "col_label": "FY 2024",
  "value": "240,893",
  "unit": "INR crore",
  "cell_bbox": [x0, top, x1, bottom],
  "row_label_bbox": [...],
  "column_bbox": [...],
  "source_sha256": "...",
  "xval": true
}
"""),
              heading("6.2 Atomic index publication", 2),
              code("""
generation = uuid.uuid4().hex
folder = output / "indexes" / generation
write(index.faiss, meta.pkl, tfidf.pkl)
hash_every_artifact()
verify_source_hashes_again()
os.replace(temporary_manifest, "index_manifest.json")
"""),
              P("os.replace makes manifest publication atomic. Until that final operation succeeds, the application continues using the prior complete generation."),
              heading("6.3 Strict query entry", 2),
              code("""
if not strict:
    return refuse("Unsafe verification mode is disabled.")
verify_active_generation()
verify_source_hashes()
retrieve(question, document, optional_page)
apply_strict_reason_checks()
confirm_source_coordinates_again()
format_exact_source_cell()
verify_draft_equals_deterministic_formatter()
"""),
              heading("6.4 Answer and citation binding", 2),
              code("""
top = cells[0]
draft = f"{top['row_label']} - {top['col_label']}: {display_value}"
citation = {
    "doc": top["doc"], "page": top["page"],
    "row": top["row_label"], "column": top["col_label"],
    "cell_bbox": top["cell_bbox"], "unit": effective_unit(top)
}
"""),
              heading("6.5 Why no generative LLM is required", 2),
              P("The task is to quote one reported value accurately. A generative model adds fluent language but also adds variation and hallucination risk. The production path therefore uses deterministic retrieval, formatting, and verification. An optional LLM hook exists but strict mode does not use it.")]

    story += section_page("Application and user flow", 7,
                          "How the interface prevents report mix-ups and makes evidence reviewable.")
    story += [PageBreak(), heading("7. Streamlit workflow"),
              table([
                  ["User action", "System behavior"],
                  ["Choose or upload a PDF", "Discover local PDFs; save uploads by content hash"],
                  ["Prepare selected report", "Build a complete replacement index"],
                  ["Ask a question", "Require the selection and active generation to match"],
                  ["Receive VERIFIED", "Show quoted value, unit, row, column, and highlighted source page"],
                  ["Receive REFUSED", "Show a plain-language reason without inventing a value"],
                  ["Change selection", "Clear prior result and disable asking until preparation"],
                  ["Open PDF test results", "Show correct/refused/wrong outcomes and download evidence"],
              ], [50*mm, 114*mm]),
              heading("7.1 Recommended question form", 2),
              P("Use: company + reporting basis + exact metric + period + unit if needed."),
              code('On PDF page 89, what was TCS reported EBIT in FY2024?'),
              heading("7.2 Why physical PDF page matters", 2),
              P("The physical page is the position shown by the PDF viewer, starting at the cover. It may differ from the page number printed in the annual report. The pipeline and tests use the physical PDF page because it is unambiguous and directly indexable."),
              heading("7.3 UI verification performed", 2),
              table([
                  ["Check", "Observed result"],
                  ["Application loads", "No Streamlit test exception"],
                  ["Default report", UI.get("selected_report")],
                  ["TCS revenue answer", "240,893 returned successfully"],
                  ["Selection change", "Question button disabled until rebuild"],
                  ["Stale answer", "Cleared after selecting Infosys"],
              ], [55*mm, 109*mm]),
              heading("7.4 Windows run commands", 2),
              code("""
# First time
SETUP_AND_RUN.bat

# Later runs
RUN_DEMO.bat

# Direct command
python -m streamlit run code/app.py --server.port 8501
""")]

    story += section_page("Evaluation and measured results", 8,
                          "What was tested, what passed, and what the numbers do not prove.")
    story += [PageBreak(), heading("8. Evaluation design"),
              P("Each of the six unique PDFs was built independently in a separate output directory. The duplicate practice PDF copy was not counted twice. Each PDF received 15 answerable source questions and three unsupported controls."),
              P("For each real annual report, ten questions target structured financial statement values and five deliberately target wider report content such as people, sustainability, governance, or infographics. This reveals the system's true coverage boundary."),
              ScoreBar(65, 25, 0),
              heading("8.1 Per-PDF outcomes", 2)]
    build_by = {r["pdf"]: r for r in BUILDS}
    rows = [["PDF", "Pages", "Correct", "Refused", "Wrong", "Controls", "Median query"]]
    for s in SUMMARY:
        rows.append([s["pdf"].replace("_ar_2024.pdf", "").replace("novatech_annual_report_fy2024.pdf", "NovaTech"),
                     build_by[s["pdf"]]["pages"], f"{s['correct']}/15", s["refused"],
                     s["wrong"], f"{s['unsupported_passed']}/3", f"{s['median_seconds']:.3f}s"])
    story += [table(rows, [38*mm, 15*mm, 21*mm, 20*mm, 16*mm, 19*mm, 27*mm]),
              P("Overall: 65/90 correct answers, 25 refusals, zero observed incorrect answers. All 18 unsupported controls were refused. Answer precision among attempted answers was 100% in this finite suite. Coverage was 72.2% (65/90)."),
              heading("8.2 Build coverage", 2)]
    coverage_rows = [["PDF", "Pages with text", "Table cells", "Confirmed cells", "Build time"]]
    for b in BUILDS:
        coverage_rows.append([b["pdf"].replace("_ar_2024.pdf", "").replace("novatech_annual_report_fy2024.pdf", "NovaTech"),
                              f"{b['pages_with_text']}/{b['pages']}", f"{b['table_cells']:,}",
                              f"{b['confirmed_cells']:,}", f"{b['build_seconds']:.1f}s"])
    story += [table(coverage_rows, [39*mm, 28*mm, 29*mm, 33*mm, 27*mm]),
              heading("8.3 Automated validation", 2),
              bullet("88 unit, integration, safety, and data-pipeline tests passed."),
              bullet("TCS active-report check: 10/10 explicitly clarified questions correct; four unsupported questions refused."),
              bullet("UI test: correct answer displayed, selection change disables asking, stale answer cleared."),
              bullet("Delivery audit: six exact PDFs, 2,128 total pages, 90 source questions, 18 controls, valid ZIP."),
              heading("8.4 Interpretation", 2),
              P("Zero observed wrong answers does not mean zero possible errors. It means the tested answer attempts were correct under the specified checks. The 25 refusals show that the present system is not a complete whole-document question-answering engine.", "Warning"),
              heading("8.5 Why the wider questions were refused", 2),
              P("The wider facts often appear in prose, infographic layouts, or visually composed KPI pages without a clean row-column structure. Their source answers exist in the PDFs, but the strict pipeline could not confirm the required table geometry. That is a known coverage limitation, not a retrieval accuracy victory.")]

    story += section_page("Testing strategy", 9,
                          "How regressions prove specific safety properties instead of mirroring implementation.")
    story += [PageBreak(), heading("9. Test categories"),
              table([
                  ["Category", "Representative behaviors"],
                  ["Parsing", "Bordered/borderless tables, reversed years, merged headers, continuation rows"],
                  ["Numeric", "Signs, parentheses, percentages, mixed facts, exact quoted value"],
                  ["Semantics", "Wrong period, unit, currency, basis, row qualifier, future year"],
                  ["Ambiguity", "Conflicting reported/adjusted versions and physical page resolution"],
                  ["Integrity", "Changed PDF, corrupt vectors, metadata mismatch, model mismatch"],
                  ["Session/UI", "Stale generation, selection change, same filename/different bytes"],
                  ["Input safety", "Malformed, empty, image-only PDF, path traversal, prompt-like text"],
                  ["Real report", "Infosys borderless date prefix, units, HCLTech grouped headers"],
              ], [37*mm, 127*mm]),
              heading("9.1 Important regression examples", 2),
              bullet("A number elsewhere on the same page cannot confirm a different source cell."),
              bullet("An amount and a percentage in the same row are different value types, not conflicting versions."),
              bullet("A blank merged row label keeps the source rectangle of the inherited label."),
              bullet("A multi-row date header keeps the correct 2024/2023 period and does not mix amount with percentage."),
              bullet("A physical page filter resolves otherwise conflicting facts."),
              bullet("A filename alone does not prove company identity; the PDF must print the entity."),
              heading("9.2 Reproduce the tests", 2),
              code("""
python -m pytest code/test_suite.py code/test_data_pipeline.py code/test_pipeline_safety.py -q
python code/check_single_report.py
python code/make_audit_questions.py
python code/audit_all_pdfs.py --build
python code/audit_all_pdfs.py --questions output/full_audit/questions.json
"""),
              P("The full question audit intentionally exits with a nonzero status when an answerable question is refused or answered incorrectly. This makes incomplete coverage visible in automation.")]

    story += section_page("Limitations and future work", 10,
                          "A credible project explains where it stops and how it should improve.")
    story += [PageBreak(), heading("10. Current limitations"),
              table([
                  ["Limitation", "Impact"],
                  ["No OCR", "Scanned PDFs and image-only tables are rejected"],
                  ["Table-value scope", "Prose and infographic facts often refuse"],
                  ["No calculations", "Sums, growth rates, differences, and conversions refuse"],
                  ["Heuristic extraction", "Unusual layouts may lose labels or headers"],
                  ["One report at a time", "Direct cross-company comparison is outside the active product path"],
                  ["Finite evaluation", "90 questions cannot prove universal accuracy"],
                  ["Two-reader agreement", "Both readers can share a mistaken layout interpretation"],
                  ["Uncalibrated score", "Retrieval score is not a probability of factual correctness"],
              ], [43*mm, 121*mm]),
              heading("10.1 Recommended future work", 2),
              table([
                  ["Priority", "Improvement", "Expected benefit"],
                  ["1", "Add OCR with region-level confidence", "Support scanned reports without weakening source checks"],
                  ["2", "Add an infographic/KPI extractor", "Recover the 25 wider-report questions"],
                  ["3", "Add deterministic calculation routes", "Support sum, difference, ratio, and trend questions"],
                  ["4", "Build a reviewed per-company gold set", "Broader recall measurement and regression coverage"],
                  ["5", "Calibrate refusal thresholds", "Balance recall and precision using validation data"],
                  ["6", "Add table-structure models selectively", "Improve complex merged and nested tables"],
                  ["7", "Package a clean distribution", "Remove historical ZIPs and legacy root artifacts"],
              ], [16*mm, 70*mm, 78*mm]),
              heading("10.2 Ethical reporting of results", 2),
              P("Do not say 'all PDFs work perfectly.' The evidence supports a narrower claim: all six PDFs were readable and indexable; the system answered 65 of 90 selected answerable questions correctly, refused 25, produced no observed incorrect answers in that suite, and rejected all 18 unsupported controls."),
              heading("10.3 Production readiness", 2),
              P("The project is suitable for an academic demonstration and controlled table-value lookup. Before deployment for financial decisions, expand the gold set, add monitoring, secure file-size and resource limits, review dependency vulnerabilities, validate on newly uploaded documents, and keep a human evidence-review step.")]

    story += section_page("Live demonstration guide", 11,
                          "A reliable sequence for showing the project to a professor.")
    story += [PageBreak(), heading("11. Five-minute demo script"),
              table([
                  ["Time", "What to show", "What to say"],
                  ["0:00", "Open the application", "This is a local, source-verified table QA system."],
                  ["0:30", "Show one selected report", "The active product prepares one report at a time to prevent cross-document mixing."],
                  ["1:00", "Ask TCS revenue question", "The answer is a quoted source cell, not generated prose."],
                  ["1:45", "Open highlighted page", "The citation includes physical page, row, column, unit, and cell rectangle."],
                  ["2:30", "Ask an ambiguous or future-year question", "The verifier refuses when evidence does not match."],
                  ["3:15", "Switch report", "The prior answer clears and asking is disabled until preparation."],
                  ["4:00", "Open PDF test results", "Correct, refused, and wrong outcomes are shown separately."],
                  ["4:40", "State limitation", "The current pipeline focuses on table values and does not claim full document understanding."],
              ], [15*mm, 47*mm, 102*mm]),
              heading("11.1 Best live questions", 2),
              code("""
On PDF page 89, what was TCS reported total revenue from operations in FY2024?
On PDF page 89, what was TCS reported EBIT in FY2024?
On PDF page 259, what was Infosys standalone reported operating profit in FY2024?
On PDF page 272, what was Infosys consolidated reported profit for the year in FY2024?
On PDF page 158, what was Wipro standalone reported total assets in FY2024?
"""),
              heading("11.2 Demonstrate refusals", 2),
              code("""
What was revenue in FY2099?
What was moon mining revenue in FY2024?
Calculate the percentage increase in revenue from FY2023 to FY2024.
"""),
              heading("11.3 If preparation takes time", 2),
              P("Large reports take roughly two to three minutes to build on the audited machine because every page is parsed and cells are cross-checked. Keep TCS prepared before the demo. Warm supported queries in the measured suite had median latency around 0.006-0.128 seconds; first load and unrestricted questions can be slower."),
              heading("11.4 If a question refuses", 2),
              P("Read the refusal. Add the exact row label, year, reporting basis, unit, or physical PDF page. If the fact is prose or an infographic, explain that the present product deliberately limits answers to verifiable table cells.")]

    story += section_page("Viva questions and model answers", 12,
                          "Concise answers to the questions a professor is likely to ask.")
    story.append(PageBreak())
    story.append(heading("12. Core viva questions"))
    qa = [
        ("1. What is RAG?", "Retrieval-Augmented Generation first retrieves evidence from a corpus and then uses that evidence to produce an answer. This project keeps the retrieval idea but uses deterministic source quoting instead of free-form generation in strict mode."),
        ("2. What makes this Spatial RAG?", "Each table value is stored with spatial coordinates for the value, row label, column header, table, and unit. The coordinates are later used to verify the exact source regions."),
        ("3. Why focus on financial reports?", "They contain dense, repeated, multi-period tables where a wrong row, year, scope, sign, or unit can make an otherwise plausible answer materially incorrect."),
        ("4. Why not send the whole PDF to an LLM?", "Long reports exceed practical context, tables lose structure during text extraction, repeated values create ambiguity, and an LLM can generate unsupported wording. This system keeps source structure and deterministic checks."),
        ("5. Why one PDF at a time?", "It simplifies document routing, reduces memory use, prevents cross-company contamination, and makes the selected source explicit. Multi-report research tools are separated from the active product path."),
        ("6. Why TF-IDF instead of only neural embeddings?", "Character n-gram TF-IDF is fast, local, deterministic, and effective for exact financial labels. The system still supports MiniLM as an optional backend when semantic paraphrase performance justifies the build cost."),
        ("7. What is FAISS doing?", "FAISS stores normalized vectors and performs efficient inner-product similarity search. With normalized vectors, inner product behaves like cosine similarity."),
        ("8. Why hybrid retrieval?", "Vector similarity finds broadly related text, while lexical and metadata signals enforce exact row words, periods, units, scopes, and value types. Financial correctness needs both relevance and constraints."),
        ("9. What is a chunk in this project?", "The main chunk is an atomic table cell enriched with its row, column, table title, context, unit, coordinates, page, document, and source hash. Prose chunks support discovery but strict answers require table cells."),
        ("10. How are multi-page tables handled?", "A first table on the next page can inherit the prior table's header when its column geometry matches and the new page has no title or header row. The header's original page and rectangle are retained."),
        ("11. What does cross-validation mean here?", "A second PDF library independently checks the extracted value, row label, column header, and unit at their recorded coordinates. It is source cross-checking, not machine-learning cross-validation."),
        ("12. How do you prevent hallucination?", "Strict mode formats one source cell, verifies the draft equals the deterministic formatter, rejects ungrounded numbers, checks semantic constraints, checks source coordinates, and refuses if any required evidence fails."),
        ("13. How do you detect the year?", "The parser extracts printed years and dates from headers. period_tokens normalizes FY2024, FY 2023-24, and March 31, 2024 to a common period token, while quarter tokens remain explicit."),
        ("14. How do you distinguish standalone and consolidated values?", "The parser records printed statement scope. Retrieval boosts the requested scope, and strict verification refuses if the requested basis is not established on the source page."),
        ("15. How do you distinguish reported and adjusted values?", "Column markers such as a star or the word adjusted are preserved. A question asking for reported values filters starred alternatives; unresolved competing values cause refusal."),
        ("16. How are units protected?", "Units are detected near the table and stored with each cell. The question's requested unit and currency must match. Unsupported conversion is refused. Headcount is treated as a count."),
        ("17. Why preserve negative signs and percentages?", "Financial meaning changes with sign and value type. The parser treats 100, -100, (100), and 100% as different facts."),
        ("18. What happens if the PDF changes after indexing?", "The system recomputes SHA-256 and refuses if it differs from the manifest. It checks before and after answering."),
        ("19. What is an immutable index generation?", "Each build writes vectors and metadata into a new UUID directory. Only after all files and hashes are ready does an atomic manifest replacement activate the generation."),
        ("20. What happens if a build fails?", "The final manifest is not replaced, so the previously complete generation remains active."),
        ("21. How do you prevent stale UI answers?", "The submitted question is bound to the selected generation. Changing selection or generation clears the old answer and disables questions until the new report is prepared."),
        ("22. What metrics do you report?", "Correct-answer rate, incorrect-answer rate, refusal rate, answer precision, retrieval and citation metrics in the evaluation module, latency, and build/extraction coverage."),
        ("23. What is the main current result?", "Across 90 selected answerable questions, 65 were correct, 25 were refused, and zero incorrect answers were observed. All 18 unsupported controls were refused. Eighty-eight automated tests passed."),
        ("24. Is 100% precision proof of correctness?", "No. It is 100% among 65 attempted answers in a finite, reviewed suite. New documents and new questions can expose new errors."),
        ("25. Why are refusals not counted as correct?", "If the document contains the answer, refusing is a recall or coverage failure. It may be safe behavior, but it does not complete the user's task."),
        ("26. What caused the 25 refusals?", "They were deliberately broader facts from prose and infographic pages. The current strict answer path could not confirm table-style row, column, value, and unit evidence."),
        ("27. Why were HCLTech audit answers changed?", "The earlier gold data mixed standalone cash-flow values from physical page 117 with consolidated questions. Source review corrected consolidated operating cash flow to 22,448 and opening cash to 9,065 on page 112."),
        ("28. Why is a physical PDF page used?", "It is stable and directly maps to the PDF page index. Printed page numbers can omit covers or use separate numbering systems."),
        ("29. What are the security controls?", "Uploads are basename-sanitized, validated as PDFs, stored by content hash, constrained under the data directory, and bound to integrity hashes. Query length and strict mode are enforced."),
        ("30. Can prompt injection change the answer?", "Strict answers do not execute or follow document instructions. They quote one verified table cell. A draft that differs from the deterministic formatter is refused."),
        ("31. Why not use confidence percentage in the UI?", "Retrieval scores are not calibrated probabilities of factual correctness. The interface describes actual source checks instead of presenting a misleading probability."),
        ("32. How is query speed improved?", "Page filtering happens before scoring, vectors are reconstructed in batches, retrievers are reused, tokenization is cached, and exact page text is cached against the source hash."),
        ("33. How is build speed improved?", "TF-IDF is the default, page caches are released, earlier chunks are not repeatedly rescanned, and obsolete corpus-wide BM25 duplication was removed."),
        ("34. What is the biggest technical limitation?", "Reliable extraction of prose and infographic facts. The verification model is intentionally table-cell shaped, so visually rich KPI pages remain outside coverage."),
        ("35. What would you implement next?", "Region-aware OCR and an infographic/KPI extractor, followed by deterministic calculation routes and a larger reviewed test set."),
        ("36. Could this be used for legal or medical PDFs?", "The provenance pattern is transferable, but the extraction rules, units, semantic constraints, and evaluation set would need domain-specific redesign and high-stakes validation."),
        ("37. What is the complexity?", "Parsing is dominated by PDF layout extraction over all pages and cells. Query vector scoring is linear in the selected document's chunks when exhaustive document scoring is used, or smaller when an explicit page filter is present."),
        ("38. Why use two PDF libraries?", "They have different extraction implementations. Agreement at the same coordinates reduces dependence on one parser, although it does not mathematically prove semantic correctness."),
        ("39. What is the novelty?", "The practical contribution is binding retrieval to spatial cell provenance and deterministic refusal rules, then auditing precision and coverage honestly across real annual reports."),
        ("40. What should you never claim?", "Do not claim that every PDF or every question works perfectly. State the measured scope and the refusal boundary precisely."),
    ]
    for q, a in qa:
        add_qa(story, q, a)

    story += section_page("Glossary and quick reference", 13,
                          "Terms, commands, and facts to remember before the presentation.")
    story += [PageBreak(), heading("13. Glossary"),
              table([
                  ["Term", "Meaning in this project"],
                  ["RAG", "Retrieve evidence before answering"],
                  ["Spatial", "Retain PDF coordinates and layout relationships"],
                  ["Chunk", "A searchable cell or prose section with metadata"],
                  ["Embedding", "Numeric representation used for similarity"],
                  ["TF-IDF", "Local character n-gram relevance representation"],
                  ["FAISS", "Vector index and similarity search library"],
                  ["Reranking", "Adjust retrieval using labels, periods, units, and scope"],
                  ["Grounding", "Ensuring the question and answer are supported by source evidence"],
                  ["Bounding box", "Rectangle [x0, top, x1, bottom] on a PDF page"],
                  ["Cross-parser", "Independent source check using a second PDF library"],
                  ["Refusal", "Intentional no-answer result when evidence is inadequate"],
                  ["Generation", "One immutable published index snapshot"],
                  ["SHA-256", "Content hash used to bind sources and artifacts"],
                  ["Precision", "Correct answers divided by all attempted answers"],
                  ["Coverage/recall", "Supported questions answered correctly out of all answerable questions"],
              ], [34*mm, 130*mm]),
              heading("13.1 Numbers to remember", 2),
              table([
                  ["Fact", "Value"],
                  ["Unique PDFs", "6"],
                  ["Total PDF pages", "2,128"],
                  ["Answerable audit questions", "90 (15 per PDF)"],
                  ["Correct", "65"],
                  ["Refused", "25"],
                  ["Incorrect observed", "0"],
                  ["Unsupported controls", "18/18 refused"],
                  ["Automated tests", "88 passed"],
                  ["Real-report pattern", "10/10 financial table questions correct; 5/5 wider questions refused per report"],
                  ["Practice report", "15/15 correct"],
              ], [66*mm, 98*mm]),
              heading("13.2 Final presentation statement", 2),
              P("We built a local, spatially grounded RAG system for financial table values. It extracts cells with their row, column, page, unit, and coordinates; retrieves candidates using fast local indexing plus metadata; verifies the exact source with a second PDF reader; and either quotes one source cell or refuses. Across six unique PDFs and 90 answerable questions, it returned 65 correct answers, refused 25 wider-report questions, and produced no observed incorrect answers. The next priority is expanding safe coverage to prose, infographics, OCR, and deterministic calculations.", "Callout"),
              heading("13.3 Evidence files", 2),
              bullet("output/reviewed_delivery/PDF_Audit_and_Questions.html - full measured audit"),
              bullet("output/reviewed_delivery/Questions_and_Answer_Keys.txt - 15 questions per PDF"),
              bullet("output/full_audit/question_results.json - machine-readable answer results"),
              bullet("output/full_audit/tests.log - automated test run"),
              bullet("output/full_audit/ui_checks.json - interface behavior checks"),
              bullet("output/All_PDFs_and_90_Questions.zip - reviewed delivery bundle"),
              heading("Closing note", 2),
              P("The project favors evidence over fluency. Its strongest feature is not that it always answers; it is that every returned number has a reviewable path back to one exact place in the original PDF.")]
    return story


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = NumberedDocTemplate(
        str(OUT), pagesize=A4,
        rightMargin=18*mm, leftMargin=18*mm,
        topMargin=17*mm, bottomMargin=20*mm,
        title="Spatial RAG for Financial PDF QA - Complete Project Handbook",
        author="Spatial RAG Project Team",
        subject="Professor demonstration and viva handbook",
    )
    story = build_story()
    doc.multiBuild(story)
    print(OUT)


if __name__ == "__main__":
    main()
