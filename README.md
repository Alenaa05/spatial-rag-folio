# Spatial financial-report question answering

Select **one report at a time**. The app quotes a table cell and shows its source PDF, physical PDF page, row, column and unit. Unsupported or ambiguous questions are refused. This is a table-value lookup tool; it does not answer arbitrary prose, chart interpretation, or calculation questions.

The core is five deterministic Python stages in one process: **extract → index → retrieve → quote → verify**. The historical `Agent` class names do not imply autonomous LLM agents. TF-IDF plus exact row/period matching is the default: no model download, API key, or LLM is needed.

## Run

On Windows, use `SETUP_AND_RUN.bat` for first setup and `RUN_DEMO.bat` afterward. Alternatively:

```text
python -m pip install -r requirements.txt
python -m streamlit run code/app.py --server.port 8501
```

Open http://localhost:8501. Preparing a large PDF still requires reading all pages; repeat questions reuse the prepared index.

The report picker also includes the imported **Adani Enterprises annual report 2025–26** (`AEL FY26.pdf`). Its 20 additional questions are saved under `output/ael_20_questions/`; the combined seven-report, 140-question collection is under `output/report_questions/`. Question text contains no page-number hints. Answers retain physical PDF pages and source coordinates as evidence.

The parser considers aligned borderless tables even when the same page contains a ruled table. It separates two-page spreads only when consecutive printed page numbers support that layout, and reads repeated large-number/small-caption cards in explicitly dated highlights panels. Ambiguous years, labels, or units still require verification. This does not add OCR or unrestricted chart interpretation.

To explicitly choose MiniLM, install `requirements-neural.txt` and set `SPATIAL_RAG_BACKEND=minilm` before building. Its weights must already be cached, or set `SPATIAL_RAG_ALLOW_MODEL_DOWNLOAD=1` during setup. Neural embedding is slower to prepare and is optional. Queries always use the exact backend saved with their index.

## Select or upload a report

1. Select an existing report, or upload a PDF and click **Save this PDF**.
2. Click **Prepare selected report**. Preparation replaces the active report only after a complete new index is ready.
3. Ask for a specific row and period. Include standalone/consolidated basis when needed.
4. Inspect the quoted value and highlighted source cell. A continued table also identifies the page containing its column header.

Uploads with the same filename are kept in separate folders based on their content hashes. Changing the selection clears prior answers and disables questions until preparation succeeds.

Example: `What was TCS total revenue from operations in FY2024?`

For competing versions: `On PDF page 89, what was TCS reported EBIT in FY2024?`

## Source checks

The **Quality checks → Table reference library** stores searchable extracted cells from all seven reports. It includes unconfirmed candidates, borderless tables and visual highlights, plus original PDF copies and full page text for checking missed or incorrect extractions. `output/table_reference/tables.sqlite` supports offline queries; each report's `cells.jsonl` retains complete coordinates, labels and provenance. The archive is a dated snapshot, not an independent ground-truth dataset or a guarantee that every visual table was extracted. Refresh it after adding reports:

```text
python code/audit_all_pdfs.py --build
python code/table_reference.py
python code/verify_reports.py
```

- Metadata and vectors are published together as immutable index generations. Failed builds leave the previous complete generation intact.
- File hashes bind an index to the exact source PDF, metadata, vectors and embedding model. The app's selected generation must match the answering generation.
- A second PDF reader checks the value, row and column at their source coordinates. Table units are checked near the table; headcount is treated as a count.
- Questions must match the source metric, period, exact date where specified, reporting basis and requested unit. Conflicting versions require clarification.
- Answers use the deterministic source formatter. Signed amounts, percentages and unsupported unit conversions cannot be replaced by generated text.
- Scanned PDFs without readable tables, unconfirmed headers, unsupported calculations and ungrounded explanations are refused. OCR is not implemented.

These are tested safeguards, not a mathematical proof of correctness for arbitrary natural-language questions or arbitrary PDF layouts. A source quote can still require human interpretation. Historical benchmark results do not establish accuracy on a newly uploaded file.

## Verify

The full audit rebuilds all six unique PDFs **one at a time in separate directories**. It leaves the active index untouched. The practice PDF under `output/pdf/` is an exact duplicate of NovaTech, so it is not counted twice.

```text
python code/make_audit_questions.py
python code/audit_all_pdfs.py --build
python code/audit_all_pdfs.py --questions output/full_audit/questions.json
```

This runs 15 source-answer questions per PDF plus 3 unsupported controls per PDF. Five questions per real report cover wider topics beyond the main financial tables. Refusing an answerable question counts as a coverage failure, not an accuracy success. See `output/full_audit/` for fresh per-PDF timings, extraction coverage, answer keys and results. A finite set of questions cannot establish perfection across all contents of a document.

```text
python -m pytest code/test_suite.py code/test_data_pipeline.py code/test_pipeline_safety.py -q
python code/check_single_report.py
```

The first command runs isolated tests without changing the active report. The second checks ten original TCS questions, ten explicitly disambiguated variants, and four unsupported questions; it requires TCS to be active and writes `output/single_report_checks.json`.

The old `VERIFY_50_QUESTIONS.bat` launcher now runs the active-report audit rather than claiming that five reports are loaded. The 50 reference cases remain available in `code/production_audit.py`; only cases belonging to the active report are tested.

## Pipeline entry points

```text
python code/run_pipeline.py build data/real_reports/tcs_ar_2024.pdf
python code/run_pipeline.py ask "What was TCS total revenue from operations in FY2024?"
```

The numbered extraction/index/query scripts use the same canonical parser and answer checks. `output/index_manifest.json` points to the active generation under `output/indexes/`. Old root-level `meta.pkl` and `index.faiss` files are legacy artifacts and are not read by the active pipeline.

Dataset acquisition, benchmarks and multi-report experiments are separate from the active report. Research tools use separate index directories. SEC HTML can be acquired and catalogued, but the answering pipeline accepts PDFs only.

## Files

- `code/agents.py`: extraction, retrieval, answer orchestration.
- `code/source_checks.py`: signs, source coordinates, metric/date/unit checks.
- `code/index_store.py`: atomic snapshot publication and integrity checks.
- `code/app.py`: single-report interface and source preview.
- `code/test_pipeline_safety.py`: regression tests for unsafe answer paths.
- `output/reviewed_delivery/PDF_Audit_and_Questions.html`: current findings, all 90 questions, source answer keys and actual results.
- `output/All_PDFs_and_90_Questions.zip`: six original PDFs plus the report and reproducible test evidence.
- `requirements-tested.txt`: direct dependency versions used for this audit (Python 3.10); optional neural dependencies are separate.

Previously created ZIP files are historical snapshots; run the updated source folder to use these changes.
