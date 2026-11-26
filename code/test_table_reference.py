"""Reference export keeps uncertain data and closes files before publishing."""
import json
import sqlite3
import zipfile
from contextlib import closing

import pymupdf
import table_reference as reference


def test_archive_keeps_uncertain_cells_and_original_source(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    source = data / "sample.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Revenue 2026 100")
        pdf.save(source)
    sha = reference.index_store.digest(source)
    base = dict(type="table_cell", doc=source.name, page=1, table_id=1,
                row_label="Revenue", col_label="2026", value="100", unit="crore",
                source_sha256=sha, cell_bbox=[100, 40, 150, 55])
    cells = [dict(base, xval=True), dict(base, value="unclear", xval=False)]
    manifest = dict(sources={source.name: {"sha256": sha}}, generation="test")
    monkeypatch.setattr(reference, "ROOT", tmp_path)
    monkeypatch.setattr(reference, "OUT", tmp_path / "archive")
    monkeypatch.setattr(reference.index_store, "load", lambda _: (manifest, None, None, cells))
    result = reference.build()
    record = result["reports"][0]
    assert record["cells"] == 2 and record["confirmed"] == 1
    assert reference.index_store.digest(reference.OUT / record["source_copy"]) == sha
    with closing(sqlite3.connect(reference.OUT / "tables.sqlite")) as db:
        assert db.execute("SELECT COUNT(*) FROM cells").fetchone()[0] == 2
        assert db.execute("SELECT value FROM cells WHERE confirmed=0").fetchone()[0] == "unclear"
    page = json.loads((reference.OUT / sha[:16] / "page_text.jsonl").read_text())
    assert page["words"] and "Revenue" in page["text"]
    with zipfile.ZipFile(reference.OUT / "table_reference.zip") as bundle:
        assert bundle.testzip() is None
        assert "tables.sqlite" in bundle.namelist()
        assert not any(name.endswith(".tmp") for name in bundle.namelist())
    # A second refresh must replace the closed database cleanly on Windows.
    assert reference.build()["reports"][0]["cells"] == 2
