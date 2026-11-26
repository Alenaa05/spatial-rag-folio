"""120 additional page-free questions, with independently transcribed PDF keys.

Run: python code/new_question_audit.py
Uses existing per-PDF audit indexes; never replaces the app's active report.
Reference page numbers are evidence metadata and are never sent to retrieval.
"""
import hashlib
import html
import json
from pathlib import Path
import re
import statistics
import time
import zipfile

import agents
import index_store
from source_checks import effective_unit, numeric_values

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "new_20_questions"
INDEXES = ROOT / "output" / "full_audit" / "indexes"


def save(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def questions():
    cases = []

    def add(company, pdf, page, year, scope, unit, rows):
        for line in rows.strip().splitlines():
            row, expected = [v.strip() for v in line.split("|")]
            metric = row.lower().replace("ebit", "EBIT").replace("dso", "DSO").replace("us$", "US$")
            metric = metric.replace("reserve bank of india", "Reserve Bank of India")
            if company == "TCS" and row in {"Americas", "Europe", "India"}:
                metric = row + " revenue"
            if company == "TCS" and row == "Others":
                metric = "revenue from other geographic segments"
            plural = metric.endswith(("expenses", "costs", "assets", "liabilities", "borrowings", "deposits", "investments", "fees", "charges")) or metric.startswith(("changes ", "purchases ", "reserves ", "balances ", "employees stock options "))
            verb = "were" if plural else "was"
            question = f"What {verb} {company}'s {scope}{metric} in FY{year}?"
            if unit == "INR thousand":
                question = f"In INR thousand, what {verb} {company}'s {scope}{metric} as at March 31, {year}?"
            cases.append(dict(company=company, pdf=pdf, question=question,
                              expected=expected, page=page, row=row, year=str(year),
                              scope=scope.strip(), unit=unit, kind="table"))

    add("HDFC Bank", "hdfc_bank_ar_2024.pdf", 213, 2023, "", "INR crore", """
Deposits and Borrowings | 2,090,160.2
Advances | 1,600,585.9
Total Income | 192,800.4
Profit Before Depreciation and Tax | 60,727.8
Profit After Tax | 44,108.7
Profit Brought Forward | 93,185.7
Total Profit Available for Appropriation | 137,294.4
Transfer to Statutory Reserve | 11,027.2
Transfer to General Reserve | 4,410.9
Balance carried over to Balance Sheet | 112,960.0
""")
    add("HDFC Bank", "hdfc_bank_ar_2024.pdf", 286, 2024, "standalone ", "INR thousand", """
Capital | 7,596,911
Employees stock options outstanding | 26,527,161
Reserves and surplus | 4,368,333,979
Deposits | 23,797,862,764
Borrowings | 6,621,530,751
Other liabilities and provisions | 1,354,379,303
Cash and balances with Reserve Bank of India | 1,786,832,228
Balances with banks and money at call and short notice | 404,641,953
Fixed assets | 113,989,878
Bills for collection | 653,328,740
""")
    add("Infosys", "infosys_ar_2024.pdf", 259, 2024, "standalone ", "INR crore", """
Selling and marketing expenses | 5,668
General and administration expenses | 5,420
Interest expense | 277
Other income, net | 7,417
Profit before tax | 35,953
Current tax | 7,306
Deferred tax | 1,413
Total comprehensive income for the year | 27,521
""")
    add("Infosys", "infosys_ar_2024.pdf", 272, 2024, "consolidated ", "INR crore", """
Other income, net | 4,711
Cost of technical sub-contractors | 12,232
Travel expenses | 1,759
Cost of software packages and others | 13,515
Communication expenses | 677
Consultancy and professional charges | 1,726
Depreciation and amortization expenses | 4,678
Finance cost | 470
Other expenses | 4,716
Total expenses | 1,22,393
Profit before tax | 35,988
Total comprehensive income for the year | 26,768
""")
    add("TCS", "tcs_ar_2024.pdf", 89, 2023, "", "INR crore", """
Total revenue from operations | 225,458
Americas | 124,336
Europe | 67,436
India | 11,271
Other operating cost | 38,677
Total cost (excluding interest & depreciation) | 166,199
EBIT | 54,237
Profit before tax | 56,907
Profit after tax attributable to shareholders of the Company | 42,147
Reserves and surplus | 90,058
""")
    add("TCS", "tcs_ar_2024.pdf", 89, 2024, "reported ", "INR crore", """
Others | 23,768
Employee cost | 140,131
Equity share capital | 362
Reserves and surplus | 90,127
Gross block of property, plant and equipment | 33,853
Total investments | 31,762
Net current assets | 66,880
""")
    add("TCS", "tcs_ar_2024.pdf", 89, 2023, "", "count", "Headcount (including subsidiaries) as on March 31st | 614,795")
    add("TCS", "tcs_ar_2024.pdf", 90, 2024, "reported ", "times", "Current Ratio | 2.5")
    add("TCS", "tcs_ar_2024.pdf", 90, 2024, "reported ", "days", "Days Sales Outstanding (DSO) in US$ terms | 67")
    add("Wipro", "wipro_ar_2024.pdf", 160, 2024, "standalone ", "INR million", """
Revenue from operations | 667,924
Other income | 30,458
Total income | 698,382
Purchases of stock-in-trade | 2,642
Changes in inventories of stock-in-trade | 179
Employee benefits expense | 382,895
Finance costs | 8,197
Depreciation, amortisation and impairment expense | 14,918
Sub-contracting and technical fees | 113,898
Facility expenses | 10,340
Software license expense for internal use | 14,880
Travel | 12,021
Communication | 2,707
Legal and professional charges | 5,612
Marketing and brand building | 2,935
Other expenses | 2,983
Total expenses | 574,207
Profit before tax | 124,175
Total tax expense | 32,989
Profit for the year | 91,186
""")
    add("HCLTech", "hcltech_ar_2024.pdf", 105, 2024, "consolidated ", "INR crore", """
Purchase of stock-in-trade | 1,754
Changes in inventories of stock-in-trade | 43
Outsourcing costs | 14,578
Finance costs | 553
Depreciation and amortization expense | 4,173
Other expenses | 6,860
Current tax | 4,626
Deferred tax charge (credit) | 631
Total tax expense | 5,257
Profit for the year | 15,702
""")
    add("HCLTech", "hcltech_ar_2024.pdf", 105, 2023, "consolidated ", "INR crore", """
Revenue from operations | 101,456
Other income | 1,358
Total income | 102,814
Purchase of stock-in-trade | 2,072
Employee benefits expense | 55,280
Outsourcing costs | 14,950
Finance costs | 353
Total expenses | 83,326
Profit before tax | 19,488
Profit after tax | 14,845
""")
    nova = [
        (2, 2023, "Cloud Services revenue", "Cloud Services", "12,450", "INR crore"),
        (2, 2023, "Industrial Automation revenue", "Industrial Automation", "8,760", "INR crore"),
        (2, 2023, "Consumer Devices revenue", "Consumer Devices", "5,210", "INR crore"),
        (2, 2023, "North America revenue", "North America", "11,830", "INR crore"),
        (2, 2024, "Europe revenue", "Europe", "9,270", "INR crore"),
        (2, 2024, "Asia Pacific revenue", "Asia Pacific", "7,250", "INR crore"),
        (2, 2023, "Asia Pacific revenue", "Asia Pacific", "6,650", "INR crore"),
        (3, 2024, "operating expenses", "Operating Expenses", "22,010", "INR crore"),
        (3, 2023, "operating expenses", "Operating Expenses", "19,870", "INR crore"),
        (3, 2023, "operating income", "Operating Income", "6,550", "INR crore"),
        (3, 2024, "net profit", "Net Profit", "6,340", "INR crore"),
        (3, 2023, "Engineering employee headcount", "Engineering", "18,400", "count"),
        (3, 2024, "Sales and Marketing employee headcount", "Sales and Marketing", "6,890", "count"),
        (3, 2023, "Sales and Marketing employee headcount", "Sales and Marketing", "6,220", "count"),
        (3, 2024, "Support Functions employee headcount", "Support Functions", "4,560", "count"),
        (3, 2023, "Support Functions employee headcount", "Support Functions", "4,310", "count"),
        (4, 2024, "term loans", "Term Loans", "2,450", "INR crore"),
        (4, 2024, "bonds", "Bonds", "1,800", "INR crore"),
        (5, 2024, "Q2 revenue", "Q2", "7,350", "INR crore"),
        (6, 2024, "Q4 revenue", "Q4", "8,110", "INR crore"),
    ]
    for page, year, metric, row, expected, unit in nova:
        cases.append(dict(company="NovaTech", pdf="novatech_annual_report_fy2024.pdf",
                          question=f"What was NovaTech's {metric} in FY{year}?", page=page,
                          year=str(year), scope="", row=row, expected=expected, unit=unit, kind="table"))
    # Stable per-report identifiers, separate from the user-facing question.
    counters = {}
    for case in cases:
        if case["unit"] == "count" and case["company"] == "NovaTech":
            department = case["row"]
            case["question"] = f'How many employees did NovaTech have in {department} in FY{case["year"]}?'
        if case["company"] == "NovaTech" and case["row"] in {"Bonds", "Term Loans"}:
            case["question"] = case["question"].replace("What was", "What were")
        number = counters.get(case["pdf"], 0) + 1
        counters[case["pdf"]] = number
        case["id"] = f'{Path(case["pdf"]).stem}-{number:02d}'
    assert len(cases) == 120
    assert all(sum(c["pdf"] == name for c in cases) == 20 for name in {c["pdf"] for c in cases})
    assert len({(c["pdf"], c["question"]) for c in cases}) == 120
    assert not any(re.search(r"\bpage\s*\d", c["question"], re.I) for c in cases)
    old = json.loads((ROOT / "output" / "full_audit" / "questions.json").read_text(encoding="utf-8"))
    old_keys = {(c["pdf"], c.get("page"), norm(c.get("row", "")), c.get("expected")) for c in old}
    assert not any((c["pdf"], c["page"], norm(c["row"]), c["expected"]) in old_keys for c in cases)
    return cases


def norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def unit_key(value):
    # The app stores Indian monetary scales without a currency prefix.
    # Explicit foreign currency markers remain distinct; missing units fail.
    value = norm(value).replace("rupees", "inr").removeprefix("inr").removeprefix("rs")
    return value.replace("crores", "crore").replace("millions", "million").replace("thousands", "thousand")


def run(cases):
    results, summaries = [], []
    for name in dict.fromkeys(c["pdf"] for c in cases):
        agents.OUT_DIR = str(INDEXES / Path(name).stem)
        manifest, _, _, chunks = index_store.load(agents.OUT_DIR)
        source = manifest["sources"][name]
        assert index_store.digest(source["path"]) == source["sha256"], "Source PDF changed"
        engine = agents.Orchestrator()
        engine.warm_up()
        current = []
        for case in [c for c in cases if c["pdf"] == name]:
            started = time.perf_counter()
            response = engine.ask(case["question"], doc_filter=name, strict=True,
                                  expected_generation=manifest["generation"])
            result = response["result"]
            citation = result.get("citation") or {}
            cell = (response.get("retrieved_cells") or [{}])[0]
            checks = {
                "verified": result.get("status") == "VERIFIED",
                "value": numeric_values(case["expected"]) == numeric_values(cell.get("value", "")),
                "document": citation.get("doc") == name,
                "row": norm(case["row"]) == norm(citation.get("row", "")),
                "period": {"y" + case["year"]} == agents.period_tokens(str(citation.get("column", "")) + " " + str(citation.get("column_display", ""))),
                "unit": unit_key(case["unit"]) == unit_key(citation.get("unit") or effective_unit(cell)),
                "independent_parser": result.get("cross_parser_confirmed") is True,
                "source_hash": citation.get("source_sha256") == source["sha256"],
            }
            # A repeated fact on another page is retained for review, not silently passed.
            checks["reference_page"] = citation.get("page") == case["page"]
            if result.get("status") == "REFUSED":
                outcome = "REFUSED"
            elif all(checks.values()):
                outcome = "PASS"
            else:
                outcome = "REVIEW"
            row = dict(case, source_sha256=source["sha256"], generation=manifest["generation"],
                       seconds=round(time.perf_counter() - started, 3), outcome=outcome,
                       result=result, checks=checks, retrieved_value=cell.get("value"))
            results.append(row)
            current.append(row)
            save("question_results.json", results)
            print(f'{case["id"]}: {outcome}: {case["question"]}', flush=True)
        summaries.append(dict(pdf=name, company=current[0]["company"], questions=len(current),
                              correct=sum(r["outcome"] == "PASS" for r in current),
                              refused=sum(r["outcome"] == "REFUSED" for r in current),
                              review=sum(r["outcome"] == "REVIEW" for r in current),
                              median_seconds=round(statistics.median(r["seconds"] for r in current), 3)))
        save("question_summary.json", summaries)
    return results, summaries


def exports(cases, results, summaries, reproduce="python code/new_question_audit.py"):
    count = len(cases)
    report_count = len(summaries)
    total_pass = sum(s["correct"] for s in summaries)
    total_refused = sum(s["refused"] for s in summaries)
    total_review = sum(s["review"] for s in summaries)
    notes = ["NEW QUESTIONS AUDIT", "", f"{count} questions: 20 for each of {report_count} unique PDFs.",
             "Questions contain no PDF page hints. Source pages appear only in the answer-key/evidence files.",
             "Expected values were transcribed from source tables before running the questions.",
             "No question repeats a source row/value/page combination from the previous 90-question set.",
             "", f"Strict passes: {total_pass}; refusals: {total_refused}; review flags: {total_review}.",
             "Refusals are coverage failures, not correct answers. Review flags are not counted as passes.",
             "The app's active index was not changed. Each PDF was queried using its own existing audit index.",
             "", "PER REPORT"]
    notes.extend(f'{s["company"]}: {s["correct"]} passed, {s["refused"]} refused, {s["review"]} need review.' for s in summaries)
    notes.extend(["", "REVIEW FLAGS"])
    for r in results:
        if r["outcome"] == "REVIEW":
            failed = ", ".join(k.replace("_", " ") for k, v in r["checks"].items() if not v)
            notes.append(f'{r["id"]}: {failed}. Expected value: {r["expected"]}; returned cell: {r["retrieved_value"]}.')
    notes.extend(["", "FILES", f"all_{count}_questions.txt: questions only, grouped by company.",
                  "*_questions.txt: one questions-only file per PDF.",
                  "checked_results.html: readable results with separate evidence details.",
                  "questions.json: question set and reference answer keys.",
                  "question_results.json: every actual app result and individual check.",
                  "question_summary.json: per-report totals.",
                  "", "REPRODUCE", reproduce,
                  "Requires the existing output/full_audit/indexes for the tested PDFs."])
    (OUT / "audit_notes.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")
    question_blocks = []
    for name in dict.fromkeys(c["pdf"] for c in cases):
        subset = [c for c in cases if c["pdf"] == name]
        block = subset[0]["company"] + "\n\n" + "\n".join(f'{i}. {c["question"]}' for i, c in enumerate(subset, 1))
        question_blocks.append(block)
        (OUT / (Path(name).stem + "_questions.txt")).write_text(block + "\n", encoding="utf-8")
    (OUT / f"all_{count}_questions.txt").write_text("\n\n".join(question_blocks) + "\n", encoding="utf-8")
    esc = lambda v: html.escape(str(v))
    sections = []
    for summary in summaries:
        subset = [r for r in results if r["pdf"] == summary["pdf"]]
        cards = []
        for i, r in enumerate(subset, 1):
            result = r["result"]
            actual = result.get("answer") or result.get("reason") or "No answer returned"
            failed = ", ".join(k.replace("_", " ") for k, v in r["checks"].items() if not v)
            cards.append(f'<article><span class="badge {r["outcome"]}">{r["outcome"]}</span><h3>{i}. {esc(r["question"])}</h3>'
                         f'<p><b>Source answer:</b> {esc(r["expected"])} {esc(r["unit"])}</p>'
                         f'<p><b>App result:</b> {esc(actual)}</p><details><summary>Evidence and checks</summary>'
                         f'<p>Reference: physical PDF page {r["page"]}; row: {esc(r["row"])}; FY{r["year"]}.</p>'
                         f'<p>{esc("Checks requiring review: " + failed if failed else "All checks passed.")}</p>'
                         f'<p>Source SHA-256: <code>{r["source_sha256"]}</code></p></details></article>')
        sections.append(f'<section id="{Path(summary["pdf"]).stem}"><h2>{esc(summary["company"])}</h2>'
                        f'<p>{summary["correct"]} passed · {summary["refused"]} refused · {summary["review"]} need review</p>' + "".join(cards) + '</section>')
    navigation = " ".join(f'<a href="#{Path(s["pdf"]).stem}">{esc(s["company"])}</a>' for s in summaries)
    report = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>120 new report questions | Checked results</title><style>
body{font:16px/1.6 system-ui,sans-serif;background:#faf9f6;color:#253b36;margin:0}main{max-width:980px;margin:auto;padding:48px 24px}h1{font-size:36px;letter-spacing:-1px}h2{margin-top:48px}h3{font-size:18px;margin:0 0 16px}nav{display:flex;gap:10px;flex-wrap:wrap}a{color:#237466;padding:8px 14px;border:1px solid #ccd9cf;border-radius:8px}article{background:white;padding:24px;border:1px solid #dce2dc;border-radius:12px;margin:16px 0}p{margin:8px 0}details{margin-top:16px;color:#617168}code{overflow-wrap:anywhere}.badge{float:right;font-size:11px;border-radius:20px;padding:4px 10px;margin:0 0 12px 12px;font-weight:700}.PASS{background:#e5f2e9;color:#206348}.REFUSED{background:#fff1d6;color:#7b5714}.REVIEW{background:#fce5e1;color:#943f32}summary{cursor:pointer}.intro{color:#617168;max-width:820px}@media print{nav{display:none}article{break-inside:avoid}}
</style><main><h1>120 new questions. Six reports.</h1>
<p class="intro">20 questions for each PDF, with no page hints in the question text. Answer keys were transcribed from the source reports before testing. The app was tested in strict mode against each report's separate index. PASS requires the value, row, year, unit, source page and independent verification to match. REFUSED means the app did not answer. REVIEW means an answer was returned but requires inspection; it is not counted as correct. This finite test does not establish accuracy for all questions.</p><nav>'''
    report = report.replace("120 new report questions", f"{count} report questions").replace("120 new questions. Six reports.", f"{count} questions. {report_count} reports.")
    total_line = f'<p><b>{total_pass} passed · {total_refused} refused · {total_review} need review</b></p>'
    (OUT / "checked_results.html").write_text(report + navigation + '</nav>' + total_line + "".join(sections) + '</main></html>', encoding="utf-8")
    with zipfile.ZipFile(OUT / f"{count}_new_questions_and_results.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(OUT.iterdir()):
            if path.suffix in {".txt", ".json", ".html"}:
                archive.write(path, path.name)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    active_manifest = ROOT / "output" / "index_manifest.json"
    active_hash = hashlib.sha256(active_manifest.read_bytes()).hexdigest()
    cases = questions()
    save("questions.json", cases)
    results, summaries = run(cases)
    exports(cases, results, summaries)
    assert hashlib.sha256(active_manifest.read_bytes()).hexdigest() == active_hash
    print(json.dumps(summaries, indent=2), flush=True)


if __name__ == "__main__":
    main()
