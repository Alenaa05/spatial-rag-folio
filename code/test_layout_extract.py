"""Regression cases for visual KPI cards and independent spread columns."""
import pdfplumber
import pymupdf
from reportlab.pdfgen import canvas

from agents import ParserAgent, period_tokens
from layout_extract import page_regions, visual_kpi_chunks
from source_checks import spatial_confirmation


def cards_pdf(path, period=True, history=False):
    pdf = canvas.Canvas(str(path), pagesize=(600, 780))
    pdf.setFont("Helvetica", 9)
    if period:
        pdf.drawString(350, 750, "Annual Report 2025-26")
    pdf.setFont("Helvetica-Bold", 30)
    pdf.drawString(40, 680, "Performance")
    pdf.drawString(40, 642, "Highlights")
    for i, (number, label) in enumerate([("1,200", "Total Income"), ("320", "Net Worth"), ("45%", "Renewable energy")]):
        y = 550 - i * 100
        pdf.setFont("Helvetica-Bold", 24)
        pdf.drawString(55, y, number)
        if "%" not in number:
            pdf.setFont("Helvetica", 16)
            pdf.drawString(40, y, "`")
            pdf.drawString(150, y, "crore")
        pdf.setFont("Helvetica", 8)
        pdf.drawString(55, y - 18, label)
    if history:
        pdf.drawString(350, 200, "Comparison with FY2024")
    pdf.save()


def test_visual_cards_have_independently_verified_coordinates(tmp_path):
    path = tmp_path / "cards.pdf"
    cards_pdf(path)
    with pdfplumber.open(path) as pdf, pymupdf.open(path) as source:
        chunks = visual_kpi_chunks(pdf.pages[0], 1, 1, path.name)
        assert len(chunks) == 3
        assert {c["value"] for c in chunks} == {"1,200", "320", "45%"}
        for chunk in chunks:
            checks = spatial_confirmation(source[0], chunk)
            assert all(checks[k] for k in ("value", "row", "column", "unit")), checks
            assert period_tokens(chunk["col_label"]) == {"y2026"}


def test_cards_do_not_invent_period_or_assign_current_year_to_history(tmp_path):
    for kwargs in [{"period": False}, {"history": True}]:
        path = tmp_path / "ambiguous.pdf"
        cards_pdf(path, **kwargs)
        with pdfplumber.open(path) as pdf:
            assert visual_kpi_chunks(pdf.pages[0], 1, 1, path.name) == []


def test_spread_keeps_opposite_tables_and_amounts_separate(tmp_path):
    path = tmp_path / "spread.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(1000, 650))
    for offset, values in [(0, [100, 80]), (500, [900, 700])]:
        pdf.setFont("Helvetica", 10)
        pdf.drawString(offset + 35, 565, "Particulars")
        pdf.drawRightString(offset + 350, 565, "2026")
        pdf.drawRightString(offset + 445, 565, "2025")
        for y, label in [(530, "Revenue"), (500, "Profit")]:
            pdf.drawString(offset + 35, y, label)
            pdf.drawRightString(offset + 350, y, str(values[0]))
            pdf.drawRightString(offset + 445, y, str(values[1]))
    pdf.drawString(35, 15, "10")
    pdf.drawString(940, 15, "11")
    # A date near the bottom must not hide the real printed footer.
    pdf.drawString(35, 35, "2026")
    pdf.save()
    with pdfplumber.open(path) as doc:
        regions = page_regions(doc.pages[0])
        assert len(regions) == 2
        parser = ParserAgent()
        left = parser._borderless_financial_chunks(regions[0], 1, 1, path.name)
        right = parser._borderless_financial_chunks(regions[1], 1, 2, path.name)
        assert {c["value"] for c in left} == {"100", "80"}
        assert {c["value"] for c in right} == {"900", "700"}
        assert all(c["cell_bbox"][0] < 500 for c in left)
        assert all(c["row_label_bbox"][0] >= 500 for c in right)


def test_landscape_without_spread_evidence_is_not_split(tmp_path):
    path = tmp_path / "landscape.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(1000, 650))
    pdf.drawString(35, 565, "Wide financial table")
    pdf.save()
    with pdfplumber.open(path) as doc:
        assert len(page_regions(doc.pages[0])) == 1


def test_borderless_extraction_runs_alongside_a_detected_grid(tmp_path):
    path = tmp_path / "mixed.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(600, 780))
    # Unrelated ruled table above a borderless financial table.
    for y in (720, 700, 680):
        pdf.line(40, y, 450, y)
    for x in (40, 250, 450):
        pdf.line(x, 680, x, 720)
    pdf.setFont("Helvetica", 10)
    pdf.drawString(45, 706, "Category")
    pdf.drawString(255, 706, "Value")
    pdf.drawString(45, 686, "Group")
    pdf.drawString(255, 686, "1")
    pdf.drawString(40, 560, "Metric")
    pdf.drawRightString(350, 560, "2026")
    pdf.drawRightString(450, 560, "2025")
    for y, name, a, b in [(530, "Revenue", "123", "100"), (500, "Profit", "22", "18")]:
        pdf.drawString(40, y, name)
        pdf.drawRightString(350, y, a)
        pdf.drawRightString(450, y, b)
    pdf.save()
    result = ParserAgent().run([str(path)])
    values = [c for c in result["chunks"] if c.get("extraction_method") == "spatial_borderless"]
    assert {c["value"] for c in values} == {"123", "100", "22", "18"}
    assert all(c["xval"] for c in values)


def test_named_highlights_disambiguate_rounded_and_precise_values(tmp_path, monkeypatch):
    import agents
    monkeypatch.setattr(agents, "OUT_DIR", str(tmp_path / "index"))
    path = tmp_path / "company.pdf"
    cards_pdf(path)
    with pymupdf.open(path) as pdf:
        page = pdf.new_page(width=600, height=780)
        for xy, text in [((40, 100), "Metric"), ((310, 100), "2026"), ((410, 100), "2025"),
                         ((40, 130), "Total Income"), ((310, 130), "1200.40"), ((410, 130), "900.30")]:
            page.insert_text(xy, text, fontsize=10)
        pdf.saveIncr()
    agents.Orchestrator().build([str(path)])
    engine = agents.Orchestrator()
    assert engine.ask("What was total income in FY2026?")["result"]["status"] == "REFUSED"
    response = engine.ask("What was total income in FY2026 in the performance highlights?")
    assert response["result"]["status"] == "VERIFIED", response["result"]
    assert response["retrieved_cells"][0]["value"] == "1,200"
    percent = engine.ask("What was renewable energy (%) in FY2026 in the performance highlights?")
    assert percent["result"]["status"] == "VERIFIED", percent["result"]
    assert percent["retrieved_cells"][0]["value"] == "45%"
