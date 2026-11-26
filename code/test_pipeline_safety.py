"""Regressions for wrong signs, source mix-ups, ambiguity and index failures."""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import agents
import index_store
from agents import ParserAgent, Orchestrator, IndexerAgent, period_tokens, word_tokens, VerifierAgent, AnswerAgent
from source_checks import numeric_values, spatial_confirmation, strict_reason


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(agents, "OUT_DIR", str(tmp_path / "index"))
    Path(agents.OUT_DIR).mkdir()


def make_table(path, rows=None, grid=True):
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    from reportlab.lib import colors
    table = Table(rows or [["Metric", "FY2026", "FY2025"], ["Revenue", "100", "90"]], colWidths=[180, 100, 100])
    style = [("ALIGN", (1, 0), (-1, -1), "RIGHT")]
    if grid:
        style.append(("GRID", (0, 0), (-1, -1), 0.5, colors.black))
    table.setStyle(TableStyle(style))
    SimpleDocTemplate(str(path)).build([table])
    return path


def fact(**changes):
    cell = dict(type="table_cell", row_label="Total revenue", col_label="FY2026",
                value="100", unit="INR crore", row_context="", table_title="Standalone",
                statement_scope="Standalone", doc="report.pdf", page=1, table_id=1,
                table_bbox=[0, 0, 100, 100], score=1.0, xval=True)
    cell.update(changes)
    return cell


def reason(question, cell=None, candidates=None):
    return strict_reason(question, cell or fact(), candidates or [], period_tokens, word_tokens)


def test_sign_and_percentage_are_distinct():
    assert numeric_values("100") != numeric_values("(100)")
    assert numeric_values("(1,000)") == numeric_values("-1000")
    assert numeric_values("100%") != numeric_values("100")


@pytest.mark.parametrize("draft", ["Total revenue: -100", "Total revenue: 100%", "Total revenue: 100 billion", "The company is bankrupt: 100"])
def test_draft_cannot_change_sign_unit_or_nonnumeric_claim(draft):
    assert VerifierAgent().run(draft, [fact()], strict=True)["status"] == "REFUSED"


def test_a_number_elsewhere_on_page_does_not_confirm_cell(tmp_path):
    import pymupdf
    path = make_table(tmp_path / "report.pdf")
    cells = ParserAgent().run([str(path)])["chunks"]
    cell = next(c for c in cells if c.get("value") == "100")
    with pymupdf.open(path) as pdf:
        assert spatial_confirmation(pdf[0], cell)["value"]
        wrong = dict(cell, value="90")
        assert not spatial_confirmation(pdf[0], wrong)["value"]
        assert not spatial_confirmation(pdf[0], dict(cell, row_label="Profit"))["row"]
        assert not spatial_confirmation(pdf[0], dict(cell, col_label="FY2025"))["column"]


@pytest.mark.parametrize("years", [("2026", "2025"), ("2025", "2026"), ("2022", "2021")])
def test_borderless_years_come_from_printed_columns(tmp_path, years):
    path = make_table(tmp_path / "new.pdf", [["Metric", *years], ["Revenue", "100", "90"]], grid=False)
    chunks = ParserAgent().run([str(path)])["chunks"]
    cells = [c for c in chunks if c.get("row_label") == "Revenue"]
    assert {(c["col_label"], c["value"]) for c in cells} == {(years[0], "100"), (years[1], "90")}
    assert all(c["xval"] for c in cells)


@pytest.mark.parametrize("question", ["Total revenue in FY2026 and FY2025?", "Total revenue in Q7 FY2026?", "Total revenue in USD million in FY2026?", "Total revenue percentage in FY2026?", "Consolidated total revenue in FY2026?", "Calculate total revenue growth in FY2026?"])
def test_unsupported_period_basis_unit_and_calculation_refuse(question):
    assert reason(question)


def test_title_year_cannot_override_cell_year():
    assert reason("Total revenue FY2026?", fact(col_label="FY2025", table_title="Revenue FY2026"))


def test_conflicting_facts_require_clarification():
    assert reason("Total revenue FY2026?", candidates=[fact(value="200")])
    assert not reason("Total revenue FY2026?", candidates=[fact(value="100")])


def test_missing_year_cannot_silently_choose_between_periods():
    assert reason("Total revenue?", candidates=[fact(col_label="FY2025", value="90")])


def test_unrelated_neighbour_cannot_authorize_subject():
    verifier = VerifierAgent()
    cells = [fact(row_label="Total assets"), fact(row_label="Revenue")]
    assert not verifier._entity_grounded("Total revenue FY2026?", cells)


def fast_index(monkeypatch):
    from sklearn.feature_extraction.text import TfidfVectorizer
    class Backend:
        def __init__(self, corpus=None, **kwargs):
            self.kind = "tfidf"
            if corpus is not None:
                self.model = TfidfVectorizer().fit(corpus)
            else:
                import pickle
                with open(kwargs["persist_path"], "rb") as stream:
                    self.model = pickle.load(stream)
        def encode(self, texts):
            return self.model.transform(texts).toarray().astype("float32")
    monkeypatch.setattr(agents, "EmbeddingBackend", Backend)


def test_snapshot_corruption_and_failed_build_preserve_active(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    source = make_table(tmp_path / "report.pdf")
    Orchestrator().build([str(source)])
    before = index_store.manifest(agents.OUT_DIR)
    with pytest.raises(Exception):
        Orchestrator().build([str(tmp_path / "missing.pdf")])
    assert index_store.manifest(agents.OUT_DIR) == before
    folder = Path(agents.OUT_DIR) / "indexes" / before["generation"]
    (folder / "meta.pkl").write_bytes(b"damaged")
    assert Orchestrator().ask("Revenue FY2026?")["result"]["status"] == "REFUSED"


def test_changed_source_and_stale_session_refuse(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    source = make_table(tmp_path / "report.pdf")
    Orchestrator().build([str(source)])
    engine = Orchestrator()
    assert engine.ask("Revenue FY2026?")["result"]["status"] == "VERIFIED"
    source.write_bytes(source.read_bytes() + b"\n%source changed")
    assert engine.ask("Revenue FY2026?")["result"]["status"] == "REFUSED"
    Orchestrator().build([str(source)])
    assert "changed" in engine.ask("Revenue FY2026?")["result"]["reason"]


def test_wrong_document_filter_refuses(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    source = make_table(tmp_path / "report.pdf")
    Orchestrator().build([str(source)])
    assert Orchestrator().ask("Revenue FY2026?", doc_filter="other.pdf")["result"]["status"] == "REFUSED"


def test_empty_scanned_report_does_not_publish(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    from reportlab.pdfgen import canvas
    source = tmp_path / "scan.pdf"
    pdf = canvas.Canvas(str(source)); pdf.rect(10, 10, 50, 50); pdf.showPage(); pdf.save()
    with pytest.raises(ValueError, match="No extractable table"):
        Orchestrator().build([str(source)])
    assert not (Path(agents.OUT_DIR) / "index_manifest.json").exists()


def test_duplicate_document_names_rejected(tmp_path):
    with pytest.raises(ValueError, match="Duplicate"):
        ParserAgent().run([str(tmp_path / "a/report.pdf"), str(tmp_path / "b/report.pdf")])


def test_public_build_requires_one_report():
    with pytest.raises(ValueError, match="exactly one"):
        Orchestrator().build(["one.pdf", "two.pdf"])


@pytest.mark.parametrize("question", ["Total revenue March 1, 2026?", "Total revenue 1 March 2026?", "Total revenue December 31, 2026?", "Total revenue 2026-03-31?"])
def test_date_mismatch_is_not_just_a_year_match(question):
    assert reason(question, fact(col_label="March 31, 2026"))


def test_matching_explicit_date_is_allowed():
    assert not reason("Total revenue March 31, 2026?", fact(col_label="March 31, 2026"))


def test_evaluation_cannot_match_a_year_or_opposite_sign():
    from evaluation import classify, retrieval_hit
    assert classify("Revenue - FY2026: -100", False, {"gold": "100"}) == "wrong"
    assert classify("Revenue - FY2026: 100", False, {"gold": "2026"}) == "wrong"
    assert classify("Revenue - FY2026: 100", False, {"gold": "100"}) == "correct"
    assert not retrieval_hit([{"value": "90", "row_context": "Previous = 100"}], {"gold": "100"})


def test_unit_must_be_printed_near_the_table(tmp_path):
    import pymupdf
    path = make_table(tmp_path / "report.pdf")
    cells = ParserAgent().run([str(path)])["chunks"]
    cell = next(c for c in cells if c.get("value") == "100")
    with pymupdf.open(path) as pdf:
        assert not spatial_confirmation(pdf[0], dict(cell, unit="INR crore"))["unit"]


def test_index_backend_is_persisted_and_cannot_silently_switch(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    source = make_table(tmp_path / "report.pdf")
    Orchestrator().build([str(source)])
    record = index_store.manifest(agents.OUT_DIR)
    assert record["backend"] == "tfidf"
    assert "tfidf.pkl" in record["files"]
    folder = Path(agents.OUT_DIR) / "indexes" / record["generation"]
    (folder / "tfidf.pkl").write_bytes(b"different model")
    assert Orchestrator().ask("Revenue FY2026?")["result"]["status"] == "REFUSED"



def test_headcount_does_not_inherit_currency_and_employee_cost_is_money():
    from source_checks import effective_unit
    assert effective_unit(fact(row_label="Headcount", unit="INR crore")) == "count"
    assert effective_unit(fact(row_label="Employee benefit expenses", unit="INR crore")) == "INR crore"
    assert reason("Headcount in crore FY2026?", fact(row_label="Headcount"))


def test_qualified_row_cannot_answer_a_broader_question():
    assert reason("Total revenue FY2026?", fact(row_label="Total overseas revenue"))


def test_ui_generation_must_match_the_retrieval_generation(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    source = make_table(tmp_path / "report.pdf")
    Orchestrator().build([str(source)])
    result = Orchestrator().ask("Revenue FY2026?", expected_generation="old-selection")["result"]
    assert result["status"] == "REFUSED"
    assert "changed" in result["reason"]


def test_two_distinct_same_named_dataset_files_remain_separate(tmp_path):
    from data_pipeline.validate_build import build_dataset
    first = tmp_path / "one"; second = tmp_path / "two"
    first.mkdir(); second.mkdir()
    a = make_table(first / "report.pdf")
    b = make_table(second / "report.pdf", [["Metric", "FY2026"], ["Revenue", "999"]])
    accepted, rejected = build_dataset([
        {"local_path": str(a), "company": "One", "form": "Annual", "fiscal_year": 2026},
        {"local_path": str(b), "company": "Two", "form": "Annual", "fiscal_year": 2026},
    ], str(tmp_path / "accepted"), str(tmp_path / "manifests"), log=lambda _: None)
    assert len(accepted) == 2 and not rejected
    assert accepted[0]["dataset_path"] != accepted[1]["dataset_path"]
    assert Path(accepted[0]["dataset_path"]).read_bytes() == a.read_bytes()
    assert Path(accepted[1]["dataset_path"]).read_bytes() == b.read_bytes()



def test_page_filter_resolves_conflicting_facts(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, PageBreak
    from reportlab.lib import colors
    source = tmp_path / "report.pdf"
    tables = []
    for value in ("100", "200"):
        table = Table([["Metric", "FY2026"], ["Revenue", value]])
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
        tables.extend([table, PageBreak()])
    SimpleDocTemplate(str(source)).build(tables[:-1])
    Orchestrator().build([str(source)])
    engine = Orchestrator()
    assert engine.ask("Revenue FY2026?")["result"]["status"] == "REFUSED"
    result = engine.ask("On PDF page 2, revenue FY2026?")["result"]
    assert result["status"] == "VERIFIED"
    assert result["citation"]["page"] == 2
    assert "200" in result["answer"]


def test_reported_filter_does_not_select_starred_alternative(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    source = make_table(tmp_path / "report.pdf", [["Metric", "FY2026*", "FY2026"], ["Revenue", "200", "100"]])
    Orchestrator().build([str(source)])
    engine = Orchestrator()
    assert engine.ask("Revenue FY2026?")["result"]["status"] == "REFUSED"
    result = engine.ask("Reported revenue FY2026?")["result"]
    assert result["status"] == "VERIFIED"
    assert "*" not in result["citation"]["column"]
    assert "100" in result["answer"]



def test_relative_period_is_not_guessed_from_filename():
    assert reason("Latest total revenue?", fact())


def test_filename_does_not_prove_company_identity(tmp_path, monkeypatch):
    fast_index(monkeypatch)
    source = make_table(tmp_path / "Wrongcompany.pdf")
    Orchestrator().build([str(source)])
    result = Orchestrator().ask("Wrongcompany revenue FY2026?")["result"]
    assert result["status"] == "REFUSED"
    assert "filename" in result["reason"]



def test_strict_checks_cannot_be_disabled_by_an_api_caller():
    result = Orchestrator().ask("Revenue FY2026?", strict=False)["result"]
    assert result["status"] == "REFUSED"
    assert VerifierAgent().run("Revenue: 100", [fact()], strict=False)["status"] == "REFUSED"


def test_amount_and_percentage_are_not_conflicting_versions():
    amount = fact()
    percent = fact(value="20%", col_label="FY2026 % Revenue")
    assert not reason("Total revenue FY2026?", amount, [amount, percent])
    assert reason("Total revenue FY2026?", amount, [amount, fact(value="200")])


def test_parenthesized_reporting_scope_is_a_heading():
    from source_checks import printed_scopes
    assert printed_scopes("Financial Performance\nResults of operations (Consolidated):") == {"consolidated"}
    assert printed_scopes("Cash flows (Standalone)") == {"standalone"}
    assert printed_scopes("We discuss consolidated results in a paragraph.") == set()


def test_carried_row_label_keeps_its_source_box(tmp_path):
    source = make_table(tmp_path / "report.pdf", [
        ["Segment", "Year", "Spend"], ["Cloud Services", "FY2025", "90"], ["", "FY2026", "100"]])
    cells = ParserAgent().run([str(source)])["chunks"]
    current = next(c for c in cells if c.get("value") == "100")
    previous = next(c for c in cells if c.get("value") == "90")
    assert current["row_label_bbox"] == previous["row_label_bbox"]
    assert current["xval"] is True


def test_grouped_amount_percent_header_keeps_date(tmp_path):
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    from reportlab.lib import colors
    source = tmp_path / "report.pdf"
    table = Table([["", "Year ended", "", "", ""],
                   ["", "31 March 2026", "", "31 March 2025", ""],
                   ["Metric", "Amount", "% Revenue", "Amount", "% Revenue"],
                   ["Revenue", "100", "100%", "90", "100%"]], colWidths=[100, 95, 70, 95, 70])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, colors.black),
                              ("SPAN", (1, 0), (4, 0)), ("SPAN", (1, 1), (2, 1)),
                              ("SPAN", (3, 1), (4, 1))]))
    SimpleDocTemplate(str(source)).build([table])
    cells = ParserAgent().run([str(source)])["chunks"]
    amount = next(c for c in cells if c.get("value") == "100")
    assert "31 March 2026" in amount["col_label"]
    assert "%" not in amount["col_label"]
    assert amount["xval"] is True


def test_real_borderless_date_prefix_and_scope():
    import pdfplumber
    import pymupdf
    source = Path(__file__).resolve().parent.parent / "data/real_reports/infosys_ar_2024.pdf"
    if not source.exists():
        pytest.skip("Optional real-report regression fixture is unavailable")
    with pdfplumber.open(source) as pdf, pymupdf.open(source) as second:
        cells = ParserAgent()._borderless_financial_chunks(pdf.pages[258], 259, 1, source.name)
        revenue = next(c for c in cells if c["row_label"] == "Revenue from operations" and "2024" in c["col_label"])
        assert "March 31" in revenue["col_label"]
        assert revenue["unit"] == "₹ crore"
        checks = spatial_confirmation(second[258], revenue)
        assert all(checks[k] for k in ("value", "row", "column", "unit"))
        assert not spatial_confirmation(second[258], dict(revenue, col_label="Year ended June 30, 2024"))["column"]


def test_particulars_date_row_is_not_treated_as_a_value(tmp_path):
    source = make_table(tmp_path / "report.pdf", [
        ["", "Year ended", "Year ended"],
        ["Particulars", "31 March 2026", "31 March 2025"],
        ["Cash", "100", "90"]])
    cells = [c for c in ParserAgent().run([str(source)])["chunks"] if c["type"] == "table_cell"]
    assert len(cells) == 2
    assert cells[0]["col_label"] == "31 March 2026"
    assert cells[0]["xval"]
