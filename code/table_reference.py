"""Save a source-bound, reviewable snapshot of every prepared PDF's table cells.

Run after audit_all_pdfs.py --build. Never changes the app's active index.
"""
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import zipfile
from contextlib import closing

import pymupdf
import index_store

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "table_reference"


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    records = []
    temp = OUT / "tables.building.sqlite"
    if temp.exists():
        temp.unlink()
    with closing(sqlite3.connect(temp)) as db:
        db.execute("CREATE TABLE cells (document TEXT, page INTEGER, table_id INTEGER, row_label TEXT, column_label TEXT, value TEXT, unit TEXT, confirmed INTEGER, method TEXT, evidence_json TEXT)")
        db.execute("CREATE TABLE pages (document TEXT, page INTEGER, text TEXT)")
        seen = set()
        for source in sorted((ROOT / "data").rglob("*.pdf")):
            sha = index_store.digest(source)
            if sha in seen:
                continue
            seen.add(sha)
            manifest, _, _, chunks = index_store.load(ROOT / "output" / "full_audit" / "indexes" / source.stem)
            assert manifest["sources"][source.name]["sha256"] == sha
            folder = OUT / sha[:16]
            folder.mkdir(exist_ok=True)
            shutil.copy2(source, folder / source.name)
            cells = [c for c in chunks if c["type"] == "table_cell"]
            with (folder / "cells.jsonl").open("w", encoding="utf-8") as stream:
                for cell in cells:
                    payload = json.dumps(cell, ensure_ascii=False)
                    stream.write(payload + "\n")
                    db.execute("INSERT INTO cells VALUES (?,?,?,?,?,?,?,?,?,?)", (
                        source.name, cell["page"], cell["table_id"], cell.get("row_label", ""),
                        cell.get("col_label", ""), cell.get("value", ""), cell.get("unit", ""),
                        int(cell.get("xval") is True), cell.get("extraction_method", "ruled_table"), payload))
            with pymupdf.open(source) as pdf, (folder / "page_text.jsonl").open("w", encoding="utf-8") as stream:
                for number, page in enumerate(pdf, 1):
                    text = page.get_text()
                    stream.write(json.dumps({"page": number, "width": page.rect.width,
                                             "height": page.rect.height, "text": text,
                                             "words": page.get_text("words")}, ensure_ascii=False) + "\n")
                    db.execute("INSERT INTO pages VALUES (?,?,?)", (source.name, number, text))
                pages = len(pdf)
            records.append(dict(pdf=source.name, sha256=sha, source_copy=f"{sha[:16]}/{source.name}",
                                generation=manifest["generation"], pages=pages, cells=len(cells),
                                confirmed=sum(c.get("xval") is True for c in cells),
                                tables=len({c["table_id"] for c in cells})))
            print(f"Archived {source.name}: {len(cells)} cells", flush=True)
        db.execute("CREATE INDEX by_document ON cells(document, page)")
        db.commit()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    temp.replace(OUT / "tables.sqlite")
    metadata = dict(created_at=datetime.now(timezone.utc).isoformat(), reports=records,
                    note="All extracted candidates are retained, including unconfirmed cells. Extraction is not exhaustive ground truth; use the archived original PDF to resolve mistakes. Page text is a fallback for missed tables. Scanned content requires visual inspection.")
    (OUT / "manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (OUT / "README.txt").write_text(metadata["note"] + "\n\nSearch tables.sqlite in the app's Quality checks tab. Each cells.jsonl preserves the complete extraction record, source hash, physical PDF page, value and coordinates. Original PDFs and full page text are stored beside it.\nRebuild: python code/audit_all_pdfs.py --build\npython code/table_reference.py\n", encoding="utf-8")
    bundle_temp = OUT / "table_reference.zip.tmp"
    with zipfile.ZipFile(bundle_temp, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in OUT.rglob("*"):
            if path.is_file() and path.suffix not in {".zip", ".tmp"}:
                bundle.write(path, path.relative_to(OUT))
    bundle_temp.replace(OUT / "table_reference.zip")
    return metadata


if __name__ == "__main__":
    build()
