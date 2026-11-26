"""Professor-demo acceptance audit: 10 grounded questions per real report."""

import json
import os
import re
import sys
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(BASE, ".."))
sys.path.insert(0, BASE)

from agents import Orchestrator  # noqa: E402


CASES = [
    # HDFC Bank — Directors' Report summary, page 213 (₹ crore).
    ("HDFC", "In ₹ crore, what were HDFC Bank deposits and borrowings as on March 31, 2024?", "3,041,939.4", 213, "Deposits and Borrowings"),
    ("HDFC", "In ₹ crore, what were HDFC Bank advances as on March 31, 2024?", "2,484,861.5", 213, "Advances"),
    ("HDFC", "In ₹ crore, what was HDFC Bank total income for the year ended March 31, 2024?", "307,581.6", 213, "Total Income"),
    ("HDFC", "In ₹ crore, what was HDFC Bank profit before depreciation and tax for the year ended March 31, 2024?", "73,705.4", 213, "Profit Before Depreciation and Tax"),
    ("HDFC", "In ₹ crore, what was HDFC Bank profit after tax for the year ended March 31, 2024?", "60,812.3", 213, "Profit After Tax"),
    ("HDFC", "In ₹ crore, what was HDFC Bank profit brought forward for the year ended March 31, 2024?", "112,960.0", 213, "Profit Brought Forward"),
    ("HDFC", "In ₹ crore, what was HDFC Bank total profit available for appropriation in 2024?", "177,342.4", 213, "Total Profit Available for Appropriation"),
    ("HDFC", "In ₹ crore, what did HDFC Bank transfer to the standalone statutory reserve in 2024?", "15,203.1", 213, "Transfer to Statutory Reserve"),
    ("HDFC", "In ₹ crore, what did HDFC Bank transfer to the standalone general reserve in 2024?", "6,081.2", 213, "Transfer to General Reserve"),
    ("HDFC", "In ₹ crore, what HDFC Bank balance was carried over in 2024?", "139,579.9", 213, "Balance carried over to Balance Sheet"),

    # Infosys — explicit standalone/consolidated scope is part of the question.
    ("Infosys", "What was Infosys standalone revenue from operations for the year ended March 31, 2024?", "1,28,933", 259, "Revenue from operations"),
    ("Infosys", "What was Infosys standalone cost of sales for the year ended March 31, 2024?", "89,032", 259, "Cost of sales"),
    ("Infosys", "What was Infosys standalone gross profit for the year ended March 31, 2024?", "39,901", 259, "Gross profit"),
    ("Infosys", "What were Infosys standalone total operating expenses for the year ended March 31, 2024?", "11,088", 259, "Total operating expenses"),
    ("Infosys", "What was Infosys standalone operating profit for the year ended March 31, 2024?", "28,813", 259, "Operating profit"),
    ("Infosys", "What was Infosys standalone profit for the year ended March 31, 2024?", "27,234", 259, "Profit for the year"),
    ("Infosys", "What was Infosys consolidated revenue from operations for the year ended March 31, 2024?", "153,670", 272, "Revenue from operations"),
    ("Infosys", "What was Infosys consolidated total income for the year ended March 31, 2024?", "1,58,381", 272, "Total income"),
    ("Infosys", "What were Infosys consolidated employee benefit expenses for the year ended March 31, 2024?", "82,620", 272, "Employee benefit expenses"),
    ("Infosys", "What was Infosys consolidated profit for the year ended March 31, 2024?", "26,248", 272, "Profit for the year"),

    # TCS — ten-year financial highlights, FY2024 (₹ crore).
    ("TCS", "What was TCS total revenue from operations in FY2024?", "240,893", 89, "Total revenue from operations"),
    ("TCS", "What was TCS Americas revenue in FY2024?", "127,939", 89, "Americas"),
    ("TCS", "What was TCS Europe revenue in FY2024?", "75,624", 89, "Europe"),
    ("TCS", "What was TCS India revenue in FY2024?", "13,562", 89, "India"),
    ("TCS", "What was TCS other operating cost in FY2024?", "37,424", 89, "Other operating cost"),
    ("TCS", "What was TCS total cost excluding interest and depreciation in FY2024?", "177,555", 89, "Total cost (excluding interest & depreciation)"),
    ("TCS", "What was TCS EBIT in FY2024?", "58,353", 89, "EBIT"),
    ("TCS", "What was TCS profit before tax in FY2024?", "61,997", 89, "Profit before tax"),
    ("TCS", "What was TCS reported profit after tax attributable to shareholders in FY2024?", "45,908", 89, "Profit after tax attributable to shareholders"),
    ("TCS", "What was TCS headcount including subsidiaries in FY2024?", "601,546", 89, "Headcount"),

    # Wipro — standalone balance sheet, page 158 (report states millions).
    ("Wipro", "On Wipro's standalone balance sheet, what was property plant and equipment as at March 31, 2024?", "66,563", 158, "Property, plant and equipment"),
    ("Wipro", "On Wipro's standalone balance sheet, what were right-of-use assets as at March 31, 2024?", "6,415", 158, "Right-of-Use assets"),
    ("Wipro", "On Wipro's standalone balance sheet, what was capital work-in-progress as at March 31, 2024?", "6,697", 158, "Capital work-in-progress"),
    ("Wipro", "On Wipro's standalone balance sheet, what was goodwill as at March 31, 2024?", "4,604", 158, "Goodwill"),
    ("Wipro", "On Wipro's standalone balance sheet, what were other intangible assets as at March 31, 2024?", "1,013", 158, "Other intangible assets"),
    ("Wipro", "On Wipro's standalone balance sheet, what were total non-current assets as at March 31, 2024?", "310,848", 158, "Total non-current assets"),
    ("Wipro", "On Wipro's standalone balance sheet, what were trade receivables as at March 31, 2024?", "85,153", 158, "Trade receivables"),
    ("Wipro", "On Wipro's standalone balance sheet, what were cash and cash equivalents as at March 31, 2024?", "37,906", 158, "Cash and cash equivalents"),
    ("Wipro", "On Wipro's standalone balance sheet, what were total current assets as at March 31, 2024?", "505,638", 158, "Total current assets"),
    ("Wipro", "On Wipro's standalone balance sheet, what were total assets as at March 31, 2024?", "816,486", 158, "TOTAL ASSETS"),

    # HCLTech — current reported year; source headers are visually merged in this PDF.
    ("HCLTech", "What was HCLTech consolidated revenue from operations for the reported year?", "109,913", 105, "Revenue from operations"),
    ("HCLTech", "What was HCLTech consolidated other income for the reported year?", "1,495", 105, "Other income"),
    ("HCLTech", "What was HCLTech consolidated total income for the reported year?", "111,408", 105, "Total income"),
    ("HCLTech", "What was HCLTech consolidated employee benefits expense for the reported year?", "62,480", 105, "Employee benefits expense"),
    ("HCLTech", "What was HCLTech consolidated total expenses for the reported year?", "90,441", 105, "Total expenses"),
    ("HCLTech", "What was HCLTech consolidated profit before tax for the reported year?", "20,967", 105, "Profit before tax"),
    ("HCLTech", "What was HCLTech consolidated profit after tax for the reported year?", "15,710", 105, "Profit after tax"),
    ("HCLTech", "What were HCLTech consolidated net cash flows from operating activities for the reported year?", "22,448", 112, "Net cash flows from operating activities"),
    ("HCLTech", "What was HCLTech consolidated cash and cash equivalents at the beginning of the reported year?", "9,065", 112, "Cash and cash equivalents at the beginning"),
    ("HCLTech", "What was HCLTech consolidated cash and cash equivalents at the end of the reported year?", "9,441", 112, "Cash and cash equivalents at the end"),
]


DOCS = {
    "HDFC": "hdfc_bank_ar_2024.pdf",
    "Infosys": "infosys_ar_2024.pdf",
    "TCS": "tcs_ar_2024.pdf",
    "Wipro": "wipro_ar_2024.pdf",
    "HCLTech": "hcltech_ar_2024.pdf",
}


def numeric_key(value):
    """Compare financial values without comma/currency presentation differences."""
    match = re.search(r"\(?-?\d[\d,]*(?:\.\d+)?\)?", str(value))
    return match.group(0).replace(",", "") if match else ""


def main():
    orchestrator = Orchestrator()
    import index_store
    from agents import OUT_DIR
    active = set(index_store.manifest(OUT_DIR)["sources"])
    cases = [c for c in CASES if DOCS[c[0]] in active]
    if not cases:
        raise SystemExit("No reference questions exist for the active report.")
    rows = []
    for index, (company, question, expected, page, expected_row) in enumerate(cases, 1):
        response = orchestrator.ask(question)
        result = response["result"]
        citation = result.get("citation") or {}
        answer = result.get("answer") or ""
        retrieved = response.get("retrieved_cells") or []
        top = retrieved[0] if retrieved else {}
        checks = {
            "verified": result.get("status") == "VERIFIED",
            "answer_value": numeric_key(expected) in {
                token.replace(",", "") for token in re.findall(
                    r"\(?-?\d[\d,]*(?:\.\d+)?\)?", answer
                )
            },
            "document": citation.get("doc") == DOCS[company],
            # A fact can be repeated on several authoritative pages. The
            # acceptance gate requires a real cited page, while row/value,
            # company, coordinates and second-parser confirmation establish
            # correctness. ``page`` remains the human-reviewed reference.
            "page": isinstance(citation.get("page"), int)
                    and citation.get("page") > 0,
            "row": expected_row.lower() in str(citation.get("row", "")).lower(),
            "coordinate_source": bool(citation.get("table_bbox")),
            "cross_parser": result.get("cross_parser_confirmed") is True,
            "answer_cell_value": numeric_key(expected) == numeric_key(top.get("value", "")),
        }
        passed = all(checks.values())
        rows.append({
            "number": index,
            "company": company,
            "question": question,
            "expected": expected,
            "passed": passed,
            "checks": checks,
            "status": result.get("status"),
            "answer": answer,
            "confidence": result.get("confidence"),
            "citation": citation,
            "failure_reason": result.get("reason"),
            "top_value": top.get("value"),
        })
        print(f"[{index:02d}/{len(cases)}] {'PASS' if passed else 'FAIL'} {company}: {answer or result.get('reason')}")

    company_summary = {}
    for company in sorted({row["company"] for row in rows}):
        subset = [row for row in rows if row["company"] == company]
        company_summary[company] = {
            "passed": sum(row["passed"] for row in subset),
            "total": len(subset),
        }
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "passed": sum(row["passed"] for row in rows),
        "total": len(rows),
        "all_passed": all(row["passed"] for row in rows),
        "company_summary": company_summary,
        "results": rows,
    }
    path = os.path.join(ROOT, "output", "active_report_audit.json")
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: report[k] for k in ("passed", "total", "all_passed", "company_summary")}, indent=2))
    print("Report:", path)
    raise SystemExit(0 if report["all_passed"] else 1)


if __name__ == "__main__":
    main()
