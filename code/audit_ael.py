"""Twenty AEL FY2026 questions, including eight visual highlights.

Keys are transcribed from physical pages 24 (printed 42) and 282 (558-559).
Page coordinates belong to the unmodified source PDF, including its spreads.
"""
import json
from pathlib import Path
import re

import new_question_audit as audit

ROOT = Path(__file__).resolve().parent.parent
AEL_OUT = ROOT / "output" / "ael_20_questions"
COMBINED = ROOT / "output" / "report_questions"


def questions():
    cases = []
    highlights = [
        ("Total Income", "1,02,943", "INR crore", "What was total income"),
        ("EBITDA", "16,464", "INR crore", "What was EBITDA"),
        ("PAT attributable to shareholders", "9,339", "INR crore", "What was PAT attributable to shareholders"),
        ("Net Worth", "89,178", "INR crore", "What was net worth"),
        ("Net External Debt", "64,051", "INR crore", "What was net external debt"),
        ("Net Fixed Assets", "1,47,056", "INR crore", "What were net fixed assets"),
        ("Renewable energy in electricity mix", "19%", "%", "What was renewable energy in electricity mix (%)"),
        ("Trees Planted", "4,29,622", "", "How many trees were planted"),
    ]
    for row, value, unit, question in highlights:
        cases.append(dict(question=f"{question} in FY2026 in the performance highlights?",
                          page=24, row=row, expected=value, unit=unit,
                          scope="Performance Highlights", kind="visual_kpi"))
    financial = [
        ("Property, Plant & Equipment", "79,685.94"),
        ("Right-of-Use Assets", "18,688.10"),
        ("Capital Work-In-Progress", "28,815.06"),
        ("Investment Properties", "284.05"),
        ("Goodwill", "898.81"),
        ("Other Intangible Assets", "15,616.91"),
        ("Revenue from Operations", "1,00,468.61"),
        ("Other Income", "2,474.63"),
        ("Cost of Materials Consumed", "27,778.49"),
        ("Employee Benefits Expense", "3,658.00"),
        ("Finance Costs", "6,019.12"),
        ("Operating and Other Expenses", "28,712.67"),
    ]
    for row, value in financial:
        verb = "were" if row.lower().endswith(("assets", "properties", "costs", "expenses")) else "was"
        cases.append(dict(question=f"What {verb} consolidated {row.lower()} in FY2026?",
                          page=282, row=row, expected=value, unit="INR crore",
                          scope="consolidated", kind="spatial_borderless"))
    for i, case in enumerate(cases, 1):
        case.update(id=f"ael_fy2026-{i:02d}", company="Adani Enterprises (AEL)", pdf="AEL FY26.pdf", year="2026")
    assert len(cases) == 20 and len({c["question"] for c in cases}) == 20
    assert not any(re.search(r"\bpage\s*\d", c["question"], re.I) for c in cases)
    return cases


def main():
    audit.OUT = AEL_OUT
    AEL_OUT.mkdir(parents=True, exist_ok=True)
    cases = questions()
    audit.save("questions.json", cases)
    results, summary = audit.run(cases)
    audit.exports(cases, results, summary, reproduce="python code/audit_ael.py")
    # Preserve the original six-report deliverables and their recorded results.
    previous = ROOT / "output" / "new_20_questions"
    combined_cases = json.loads((previous / "questions.json").read_text(encoding="utf-8")) + cases
    combined_results = json.loads((previous / "question_results.json").read_text(encoding="utf-8")) + results
    combined_summary = json.loads((previous / "question_summary.json").read_text(encoding="utf-8")) + summary
    audit.OUT = COMBINED
    COMBINED.mkdir(parents=True, exist_ok=True)
    audit.save("questions.json", combined_cases)
    audit.save("question_results.json", combined_results)
    audit.save("question_summary.json", combined_summary)
    audit.exports(combined_cases, combined_results, combined_summary,
                  reproduce="python code/new_question_audit.py\npython code/audit_ael.py")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
