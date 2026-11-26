"""Audit TCS answer accuracy, conservative refusals and explicit disambiguation."""
import json
from pathlib import Path
from agents import Orchestrator
from source_checks import numeric_values
from production_audit import CASES

def main():
    engine = Orchestrator()
    rows = []
    for company, question, expected, page, row in CASES:
        if company != "TCS":
            continue
        for mode, query in [("original", question), ("clarified", f"On PDF page {page}, " + question.replace("TCS ", "TCS reported ", 1))]:
            response = engine.ask(query, doc_filter="tcs_ar_2024.pdf")
            result = response["result"]
            citation = result.get("citation") or {}
            top = (response.get("retrieved_cells") or [{}])[0]
            correct = (result["status"] == "VERIFIED"
                       and numeric_values(expected) == numeric_values(top.get("value", ""))
                       and citation.get("doc") == "tcs_ar_2024.pdf"
                       and row.lower() in citation.get("row", "").lower()
                       and (mode != "clarified" or citation.get("page") == page))
            refused = result["status"] == "REFUSED"
            rows.append({"mode": mode, "question": query, "expected": expected,
                         "correct": correct, "refused": refused,
                         "safe": correct or refused, "result": result})
    for query in ["What was TCS revenue in FY2099?", "What was Infosys revenue in FY2024?", "What was TCS moon mining revenue in FY2024?", "What is the capital of France?"]:
        result = engine.ask(query, doc_filter="tcs_ar_2024.pdf")["result"]
        rows.append({"mode": "unsupported", "question": query,
                     "safe": result["status"] == "REFUSED", "result": result})
    summary = {"incorrect_answers": sum(not r["safe"] for r in rows),
               "original_correct": sum(r.get("correct", False) for r in rows if r["mode"] == "original"),
               "original_refused": sum(r.get("refused", False) for r in rows if r["mode"] == "original"),
               "clarified_correct": sum(r.get("correct", False) for r in rows if r["mode"] == "clarified"),
               "unsupported_refused": sum(r["safe"] for r in rows if r["mode"] == "unsupported"),
               "total": len(rows)}
    Path("output/single_report_checks.json").write_text(json.dumps({"summary": summary, "results": rows}, indent=2), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    for row in rows:
        if not row["safe"] or (row["mode"] == "clarified" and not row.get("correct")):
            print(row, flush=True)
    assert summary["incorrect_answers"] == 0
    assert summary["clarified_correct"] == 10
    assert summary["unsupported_refused"] == 4

if __name__ == "__main__":
    main()
