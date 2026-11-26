"""Build a portable, human-readable question bank and exact-source PDF bundle."""
import html
import json
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / "output" / "full_audit"
DEST = ROOT / "output" / "reviewed_delivery"


def esc(value):
    return html.escape(str(value))


def main():
    results = json.loads((AUDIT / "question_results.json").read_text(encoding="utf-8"))
    summary = json.loads((AUDIT / "question_summary.json").read_text(encoding="utf-8"))
    builds = json.loads((AUDIT / "build_results.json").read_text(encoding="utf-8"))
    by_name = {r["pdf"]: r for r in builds}
    DEST.mkdir(parents=True, exist_ok=True)
    (DEST / "pdfs").mkdir(exist_ok=True)
    for r in builds:
        shutil.copy2(r["path"], DEST / "pdfs" / r["pdf"])
    for name in ("questions.json", "question_results.json", "question_summary.json", "build_results.json", "tests.log", "ui_checks.json", "pdf_inventory.json"):
        shutil.copy2(AUDIT / name, DEST / name)
    correct = sum(s["correct"] for s in summary)
    refused = sum(s["refused"] for s in summary)
    wrong = sum(s["wrong"] for s in summary)
    body = [f'''<header><p class="eyebrow">SPATIAL RAG / SOURCE REVIEW / 8 OCTOBER 2026</p>
        <h1>PDF checks &amp; question bank</h1>
        <p>Six unique PDFs. Fifteen source-answer questions per PDF. Three unsupported controls per PDF.</p>
        <div class="metrics"><b>{correct}/90 correct answers</b><b>{refused} refused</b><b>{wrong} incorrect</b></div>
        <p><strong>This is not a claim that every PDF works perfectly.</strong> Every page was processed,
        but answer tests sample selected source facts. The real-report set includes five wider-report questions
        per PDF to expose gaps in prose, infographics, and non-financial reporting.</p></header>
        <nav><a href="#summary">Results</a> <a href="#findings">Changes and limits</a> <a href="#questions">All questions</a></nav>
        <section id="summary"><h2>Measured results</h2><div class="scroll"><table><thead><tr>
        <th>PDF download</th><th>Pages</th><th>Correct / 15</th><th>Refused</th><th>Incorrect</th>
        <th>Controls / 3</th><th>Build (s)</th><th>Median query (s)</th></tr></thead><tbody>''']
    for s in summary:
        b = by_name[s["pdf"]]
        body.append(f'<tr><td><a href="pdfs/{esc(s["pdf"])}">{esc(s["pdf"])}</a></td><td>{b["pages"]}</td>'
                    f'<td>{s["correct"]}</td><td>{s["refused"]}</td><td>{s["wrong"]}</td>'
                    f'<td>{s["unsupported_passed"]}</td><td>{b["build_seconds"]}</td><td>{s["median_seconds"]}</td></tr>')
    body.append('''</tbody></table></div><p>Latency is measured after loading the index, using explicit PDF-page questions.
        First load and questions without a page constraint can be slower. Precision counts correct answers among
        answered questions; refusals reduce coverage. Unsupported controls are excluded from the 90-question score.</p></section>
        <section id="findings"><h2>What changed</h2><ul>
        <li>The default uses local TF-IDF; neural embeddings are optional. No model download is needed for normal use.</li>
        <li>Page-specific retrieval filters before scoring, and bounded token caches avoid repeated text processing.</li>
        <li>Page text is cached against the exact source hash. Integrity hashes are still checked before and after each answer.</li>
        <li>Extraction releases each page's cached layout and avoids rescanning all previous chunks for every table.</li>
        <li>Repaired cells keep their coordinates; narrow columns avoid combining adjacent amounts and percentages.</li>
        <li>Merged dates, date prefixes, and carried row labels retain source evidence.</li>
        <li>Amount and percentage columns are distinguished when checking for conflicting values.</li>
        <li>Two HCLTech gold references were corrected: consolidated operating cash flow is 22,448 and opening cash is
        9,065 on physical PDF page 112. The old 15,282 and 2,374 references belonged to standalone cash flow on page 117.</li>
        <li>The interface provides PDF downloads, tested question examples, and separate correct/refused/incorrect counts.</li>
        </ul><h2>Architecture and remaining limits</h2><p>The core is a single-process deterministic pipeline:
        extract → index → retrieve → quote → verify. The old Agent class names are ordinary Python stages.
        Rewriting the working source-verification and atomic-index machinery would add unnecessary risk.</p>
        <p>Answers require one checkable table cell with a source page, row, column and unit. Prose questions,
        complex infographics, scanned content needing OCR, calculations, uncertain headers and unresolved conflicting
        figures remain unsupported. A refusal is safer than an invented answer, but it is still a coverage failure
        when the PDF contains the requested fact. Two readers agreeing does not establish universal semantic correctness.</p>
        <p>These are existing 2023–24 reports, not a newly downloaded or current-year financial dataset. Acquisition tools
        were inspected and tested locally; live external downloads were not exercised. Historical ZIPs and metrics are
        not current validation evidence. See <a href="tests.log">the automated test log</a>.</p></section>
        <section id="questions"><h2>90 questions with source answer keys</h2>
        <p>Page numbers below mean the PDF viewer's physical page number, which can differ from the number printed
        on the report. Expected answers were transcribed from the source, not inferred from a successful retrieval.
        A REFUSED entry still includes the source answer so it can be checked manually.</p>''')
    text = ["PDF QUESTION BANK - 8 OCTOBER 2026", "Physical PDF page numbers. Source answers are not necessarily answers supported by the pipeline.", ""]
    for s in summary:
        name = s["pdf"]
        body.append(f'<h3>{esc(name)}</h3><p><a href="pdfs/{esc(name)}">Open PDF</a> · SHA-256: <code>{by_name[name]["sha256"]}</code></p><ol>')
        text.extend([name, "=" * len(name)])
        for i, r in enumerate([r for r in results if r["pdf"] == name and not r.get("unsupported")], 1):
            expected = str(r["expected"]) + (" " + r["unit"] if r.get("unit") and r["unit"] != "%" else "")
            reason = r["result"].get("reason")
            body.append(f'<li><p><strong>{esc(r["question"])}</strong></p><p>Source answer: <b>{esc(expected)}</b>'
                        f' · PDF page {r["page"]} · {esc(r["section"])} · <span class="{r["outcome"].lower()}">{r["outcome"]}</span></p>'
                        + (f'<p class="reason">{esc(reason)}</p>' if reason else '') + '</li>')
            text.extend([f'{i}. {r["question"]}', f'   Source answer: {expected} | PDF page {r["page"]} | {r["outcome"]}',
                         f'   {reason}' if reason else '', ''])
        body.append('</ol>')
    body.append('''</section><section><h2>Reproduce</h2><pre>python -m pip install -r requirements.txt
python -m pytest code/test_suite.py code/test_data_pipeline.py code/test_pipeline_safety.py -q
python code/make_audit_questions.py
python code/audit_all_pdfs.py --build
python code/audit_all_pdfs.py --questions output/full_audit/questions.json</pre>
        <p>The question audit exits with failure if any answerable question is refused or answered incorrectly.
        Full machine-readable evidence: <a href="question_results.json">results</a>,
        <a href="questions.json">questions</a>, <a href="build_results.json">builds</a>.</p></section>''')
    css = '''body{font:16px/1.6 system-ui,sans-serif;background:#f3f5f7;color:#172c3b;margin:0}header,section,nav{max-width:1100px;margin:auto;padding:28px 36px;background:white}header{background:#12384a;color:white}h1{font-size:40px;line-height:1.15}h2{font-size:26px;margin-top:12px}h3{padding-top:28px;border-top:2px solid #ddd}.eyebrow{letter-spacing:2px;font-size:12px}.metrics{display:flex;gap:30px;flex-wrap:wrap;padding:20px 0;font-size:21px}a{color:#116b83}nav{display:flex;gap:24px;border-bottom:1px solid #ddd}table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:12px;border-bottom:1px solid #ddd}th{background:#e9f0f3}.scroll{overflow:auto}li{padding:7px 0}li p{margin:5px 0}.pass{color:#176640;font-weight:bold}.refused{color:#8a5700;font-weight:bold}.wrong{color:#b21e29;font-weight:bold}.reason{color:#626e77;font-size:14px}code{font-size:11px;overflow-wrap:anywhere}pre{overflow:auto;background:#edf1f4;padding:18px}@media print{nav{display:none}header,section{padding:15px;background:white;color:black}h3{break-before:page}li{break-inside:avoid}}'''
    (DEST / "PDF_Audit_and_Questions.html").write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PDF Audit and Questions</title><style>'+css+'</style><body>'+''.join(body)+'</body></html>', encoding="utf-8")
    (DEST / "Questions_and_Answer_Keys.txt").write_text('\n'.join(text), encoding="utf-8")
    with zipfile.ZipFile(ROOT / "output" / "All_PDFs_and_90_Questions.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(DEST.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(DEST))
    print(DEST / "PDF_Audit_and_Questions.html")


if __name__ == "__main__":
    main()
