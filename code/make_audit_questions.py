"""Source-reviewed questions: ten financial facts and five wider-report facts.

Expected answers are transcribed from PDF pages, never generated from retrieval.
Page numbers are physical PDF pages, not the reports' printed page labels.
"""
import json
from pathlib import Path
from production_audit import CASES, DOCS

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "full_audit"

EXTRA = {
    "HCLTech": [
        (7, "What full-year dividend per share did HCLTech pay in FY2024?", "52", "dividend", "INR per share", "CEO letter"),
        (16, "How many countries are shown in HCLTech's global footprint?", "60", "Countries", "count", "Global operations"),
        (48, "How many countries were represented in HCLTech MentorMe programs?", "53", "countries", "count", "People and training"),
        (59, "What percentage of HCLTech overall energy consumption was renewable energy?", "19%", "Renewable energy", "%", "Environment"),
        (123, "What percentage of HCLTech foundation beneficiaries were female?", "54%", "female", "%", "Social responsibility"),
    ],
    "HDFC": [
        (33, "What was HDFC Bank employee base in FY2024?", "2,13,527", "Employee base", "count", "People"),
        (44, "What percentage was HDFC Bank women representation on the Board in FY2024?", "25%", "Women representation on the Board", "%", "Governance"),
        (98, "What was HDFC Bank Renewable Electricity (Solar Rooftop & Green Tariff) energy consumption?", "11,772.84", "Renewable Electricity", "GJ", "Environment"),
        (33, "What were HDFC Bank CSR Spends on Parivartan projects?", "945.31", "CSR Spends", "INR crore", "Social responsibility"),
        (33, "What was HDFC Bank total banking outlets?", "23,920", "Total Banking Outlets", "count", "Distribution"),
    ],
    "Infosys": [
        (10, "How many employees did Infosys report?", "3,17,240", "Employees", "count", "Corporate overview"),
        (21, "What were Infosys annual average training hours per employee?", "74.6", "Annual average training hours per employee", "hours", "People and training"),
        (21, "What percentage was Infosys share of renewables in India operations?", "67.52%", "Share of renewables", "%", "Environment"),
        (21, "What were Infosys global CSR spends?", "577", "Global CSR spends", "INR crore", "Social responsibility"),
        (21, "How many patents were in Infosys portfolio?", "796", "Patents in the portfolio", "count", "Innovation"),
    ],
    "TCS": [
        (18, "How many nationalities were in TCS workforce?", "152", "Nationalities", "count", "People"),
        (19, "What were TCS average learning hours per employee?", "87.1", "Average Learning Hours", "hours", "Training"),
        (24, "What percentage of TCS total energy consumed was renewable energy?", "74%", "Renewable energy", "%", "Environment"),
        (8, "What was TCS total dividend per share for the year?", "73", "dividend", "INR per share", "CEO letter"),
        (18, "How many unique patents were filed by women at TCS?", "797", "Unique patents", "count", "Innovation"),
    ],
    "Wipro": [
        (17, "What was Wipro total employees?", "234,054", "Total Employees", "count", "People"),
        (37, "What was Wipro new hires?", "40,183", "New Hires", "count", "Hiring"),
        (65, "What percentage of Wipro total energy consumption was renewable energy in FY2024?", "76%", "Renewable Energy", "%", "Environment"),
        (17, "What was Wipro CSR spend?", "2,086", "CSR Spend", "INR million", "Social responsibility"),
        (37, "What was Wipro number of new customers?", "229", "Number of New Customers", "count", "Customers"),
    ],
}


def main():
    cases = []
    for company, name in DOCS.items():
        for co, original, expected, page, row in CASES:
            if co != company:
                continue
            scope = "standalone " if "standalone" in original else "consolidated " if "consolidated" in original else ""
            # Page 112 belongs to the consolidated section, but does not print
            # that scope in its own heading. State the exact physical page.
            if company == "HCLTech" and page == 112:
                scope = ""
            # HDFC's summary has no standalone heading on this page.
            if company == "HDFC":
                scope = ""
            full_row = row
            if company == "TCS" and row == "Headcount":
                full_row = "Headcount including subsidiaries"
            if company == "HCLTech" and "Cash and cash equivalents at" in row:
                full_row += " of the year"
            q = f"On PDF page {page}, what was {company} {scope}reported {full_row} in FY2024?"
            cases.append(dict(pdf=name, question=q, original_question=original, expected=expected,
                              page=page, row=row, section="Financial statements", kind="table",
                              unit="count" if row == "Headcount" else "INR million" if company == "Wipro" else "INR crore"))
        for page, q, expected, row, unit, section in EXTRA[company]:
            cases.append(dict(pdf=name, question=f"On PDF page {page}, {q[0].lower()+q[1:]}",
                              expected=expected, page=page, row=row, unit=unit, section=section,
                              kind="wider_report"))
    name = "novatech_annual_report_fy2024.pdf"
    facts = [
        (2, "Cloud Services revenue", "15,320", "Cloud Services", "FY2024"),
        (2, "Industrial Automation revenue", "9,940", "Industrial Automation", "FY2024"),
        (2, "Consumer Devices revenue", "4,870", "Consumer Devices", "FY2024"),
        (2, "North America revenue", "13,610", "North America", "FY2024"),
        (2, "Europe revenue", "7,940", "Europe", "FY2023"),
        (3, "Operating Income", "8,120", "Operating Income", "FY2024"),
        (3, "Net Profit", "4,980", "Net Profit", "FY2023"),
        (3, "Engineering employee headcount", "20,150", "Engineering", "FY2024"),
        (3, "Total Employees", "31,600", "Total Employees", "FY2024"),
        (4, "Total Debt", "4,250", "Total Debt", "FY2024"),
        (4, "Term Loans", "3,600", "Term Loans", "FY2023"),
        (5, "Q1 revenue", "6,980", "Q1", "FY2024"),
        (6, "Q3 revenue", "7,690", "Q3", "FY2024"),
        (6, "Q4 revenue", "7,110", "Q4", "FY2023"),
        (6, "Cloud Services R&D Spend", "1,610", "Cloud Services", "FY2024"),
    ]
    for page, metric, expected, row, year in facts:
        cases.append(dict(pdf=name, question=f"On PDF page {page}, what was {metric} in {year}?",
                          expected=expected, page=page, row=row, section="Synthetic financial tables", kind="table",
                          unit="count" if "employee" in metric.lower() else "INR crore"))
    for name in [*DOCS.values(), name]:
        for q in ["What was revenue in FY2099?", "What was moon mining revenue in FY2024?", "Calculate the percentage increase in revenue from FY2023 to FY2024."]:
            cases.append(dict(pdf=name, question=q, unsupported=True, kind="negative_control"))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "questions.json").write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(cases)} cases: 90 answerable source questions plus 18 negative controls.")


if __name__ == "__main__":
    main()
