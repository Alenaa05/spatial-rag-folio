"""
00_make_test_pdf.py — Generate a realistic MULTI-TABLE financial test PDF
=========================================================================
Why: to verify the pipeline end-to-end we need a document whose true
values we KNOW. This script creates "NovaTech Industries Annual Report
FY2024" with deliberately tricky layout:

  * Page 1: prose (management discussion)
  * Page 2: TWO tables side-by-side vertically — "Revenue by Segment" and
            "Revenue by Geography" — with SIMILAR row/column shapes.
            This is the classic trap page where naive RAG mixes numbers.
  * Page 3: Income Statement + Employee Headcount tables (another trap:
            both contain year columns FY2023/FY2024).
  * Page 4: Debt schedule table + prose about risks.

It also writes qa_gold.json with 12 questions + true answers, including
trap questions, so 05/evaluation runs with real ground truth.

Run:  python 00_make_test_pdf.py
"""

import json
import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                Table, TableStyle, PageBreak)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

BASE = os.path.dirname(__file__)
DATA_DIR = os.path.join(BASE, "..", "data")
os.makedirs(DATA_DIR, exist_ok=True)
PDF_PATH = os.path.join(DATA_DIR, "novatech_annual_report_fy2024.pdf")
QA_PATH = os.path.join(BASE, "..", "qa_gold.json")

styles = getSampleStyleSheet()
H = ParagraphStyle("H", parent=styles["Heading2"], spaceBefore=14, spaceAfter=4)
B = styles["BodyText"]

GRID = TableStyle([
    ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9e2f3")),
    ("FONTSIZE", (0, 0), (-1, -1), 9),
    ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
])

def tbl(data, widths):
    t = Table(data, colWidths=widths)
    t.setStyle(GRID)
    return t

story = []

# ---------- Page 1: prose ----------
story.append(Paragraph("NovaTech Industries Limited - Annual Report FY2024", styles["Title"]))
story.append(Paragraph("Management Discussion and Analysis", H))
story.append(Paragraph(
    "NovaTech Industries delivered strong performance in FY2024 driven by demand for "
    "cloud services and industrial automation. The Board remains focused on disciplined "
    "capital allocation, debt reduction and expansion in North America and Europe. "
    "Supply chain risks eased during the year although semiconductor lead times remain "
    "elevated. The company continued to invest in research and development across all "
    "segments and expanded its delivery centres in India and Mexico.", B))
story.append(PageBreak())

# ---------- Page 2: TRAP PAGE — two similar tables ----------
story.append(Paragraph("Revenue by Segment (Rs. crore)", H))
story.append(tbl([
    ["Segment", "FY2023", "FY2024"],
    ["Cloud Services", "12,450", "15,320"],
    ["Industrial Automation", "8,760", "9,940"],
    ["Consumer Devices", "5,210", "4,870"],
    ["Total", "26,420", "30,130"],
], [6*cm, 3*cm, 3*cm]))
story.append(Spacer(1, 24))
story.append(Paragraph("Revenue by Geography (Rs. crore)", H))
story.append(tbl([
    ["Region", "FY2023", "FY2024"],
    ["North America", "11,830", "13,610"],
    ["Europe", "7,940", "9,270"],
    ["Asia Pacific", "6,650", "7,250"],
    ["Total", "26,420", "30,130"],
], [6*cm, 3*cm, 3*cm]))
story.append(PageBreak())

# ---------- Page 3: TRAP PAGE 2 ----------
story.append(Paragraph("Consolidated Income Statement (Rs. crore)", H))
story.append(tbl([
    ["Line Item", "FY2023", "FY2024"],
    ["Revenue", "26,420", "30,130"],
    ["Operating Expenses", "19,870", "22,010"],
    ["Operating Income", "6,550", "8,120"],
    ["Net Profit", "4,980", "6,340"],
], [6*cm, 3*cm, 3*cm]))
story.append(Spacer(1, 24))
story.append(Paragraph("Employee Headcount", H))
story.append(tbl([
    ["Category", "FY2023", "FY2024"],
    ["Engineering", "18,400", "20,150"],
    ["Sales and Marketing", "6,220", "6,890"],
    ["Support Functions", "4,310", "4,560"],
    ["Total Employees", "28,930", "31,600"],
], [6*cm, 3*cm, 3*cm]))
story.append(PageBreak())

# ---------- Page 4: debt + risk prose ----------
story.append(Paragraph("Debt Schedule (Rs. crore)", H))
story.append(tbl([
    ["Instrument", "FY2023", "FY2024"],
    ["Term Loans", "3,600", "2,450"],
    ["Bonds", "2,100", "1,800"],
    ["Total Debt", "5,700", "4,250"],
], [6*cm, 3*cm, 3*cm]))
story.append(Spacer(1, 16))
story.append(Paragraph("Principal Risks", H))
story.append(Paragraph(
    "The company identifies semiconductor supply concentration, foreign exchange "
    "volatility and cybersecurity threats as its principal business risks. Total debt "
    "was reduced during the year as part of the deleveraging programme.", B))

# ---------- Page 5-6: MULTI-PAGE table (Quarterly Revenue, split) ----------
story.append(PageBreak())
story.append(Paragraph("Quarterly Revenue Detail (Rs. crore)", H))
story.append(tbl([
    ["Quarter", "FY2023", "FY2024"],
    ["Q1", "6,110", "6,980"],
    ["Q2", "6,480", "7,350"],
], [6*cm, 3*cm, 3*cm]))
story.append(PageBreak())
# continuation on next page: SAME columns, NO header row, NO title
story.append(tbl([
    ["Q3", "6,720", "7,690"],
    ["Q4", "7,110", "8,110"],
], [6*cm, 3*cm, 3*cm]))
story.append(Spacer(1, 24))
# ---------- MERGED-CELL style table: blank row labels continue above ----------
story.append(Paragraph("R&amp;D Spend by Segment and Year (Rs. crore)", H))
story.append(tbl([
    ["Segment", "Year", "Spend"],
    ["Cloud Services", "FY2023", "1,240"],
    ["", "FY2024", "1,610"],
    ["Industrial Automation", "FY2023", "870"],
    ["", "FY2024", "1,020"],
], [6*cm, 3*cm, 3*cm]))

def page_decoration(canvas, document):
    """Add an unobtrusive audit-friendly footer to every page."""
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#c8d0dc"))
    canvas.line(2 * cm, 1.35 * cm, A4[0] - 2 * cm, 1.35 * cm)
    canvas.setFillColor(colors.HexColor("#536070"))
    canvas.setFont("Helvetica", 8)
    canvas.drawString(2 * cm, 0.95 * cm, "NovaTech Industries | FY2024 | Synthetic test report")
    canvas.drawRightString(A4[0] - 2 * cm, 0.95 * cm,
                           f"Page {document.page}")
    canvas.restoreState()


doc = SimpleDocTemplate(PDF_PATH, pagesize=A4, title="NovaTech AR FY2024",
                        bottomMargin=2 * cm)
doc.build(story, onFirstPage=page_decoration, onLaterPages=page_decoration)
print("Wrote test PDF ->", PDF_PATH)

# ---------- Gold QA set (true answers from the tables above) ----------
qa = [
    {"q": "What was revenue from Cloud Services in FY2024?", "gold": "15320", "gold_page": 2, "gold_table_title": "Revenue by Segment"},
    {"q": "What was revenue from Cloud Services in FY2023?", "gold": "12450", "gold_page": 2, "gold_table_title": "Revenue by Segment"},
    {"q": "What was revenue from North America in FY2024?", "gold": "13610", "gold_page": 2, "gold_table_title": "Revenue by Geography"},   # trap: same page as segments
    {"q": "What was revenue from Europe in FY2023?", "gold": "7940", "gold_page": 2, "gold_table_title": "Revenue by Geography"},           # trap
    {"q": "What was revenue from Industrial Automation in FY2024?", "gold": "9940", "gold_page": 2, "gold_table_title": "Revenue by Segment"},
    {"q": "What was revenue from Asia Pacific in FY2024?", "gold": "7250", "gold_page": 2, "gold_table_title": "Revenue by Geography"},     # trap
    {"q": "What was operating income in FY2024?", "gold": "8120", "gold_page": 3, "gold_table_title": "Consolidated Income Statement"},
    {"q": "What was net profit in FY2023?", "gold": "4980", "gold_page": 3, "gold_table_title": "Consolidated Income Statement"},
    {"q": "How many engineering employees were there in FY2024?", "gold": "20150", "gold_page": 3, "gold_table_title": "Employee Headcount"},  # trap: same page as income stmt
    {"q": "What was the total employee headcount in FY2024?", "gold": "31600", "gold_page": 3, "gold_table_title": "Employee Headcount"},      # trap
    {"q": "What was total debt in FY2024?", "gold": "4250", "gold_page": 4, "gold_table_title": "Debt Schedule"},
    {"q": "What were term loans in FY2023?", "gold": "3600", "gold_page": 4, "gold_table_title": "Debt Schedule"},
    {"q": "What was Q3 revenue in FY2024?", "gold": "7690", "gold_page": 6, "gold_table_title": "Quarterly Revenue Detail"},        # multi-page continuation
    {"q": "What was Q4 revenue in FY2023?", "gold": "7110", "gold_page": 6, "gold_table_title": "Quarterly Revenue Detail"},        # multi-page continuation
    {"q": "What was R&D spend for Cloud Services in FY2024?", "gold": "1610", "gold_page": 6, "gold_table_title": "R&D Spend"},          # merged cell
    {"q": "What was R&D spend for Industrial Automation in FY2024?", "gold": "1020", "gold_page": 6, "gold_table_title": "R&D Spend"},   # merged cell
]
with open(QA_PATH, "w") as f:
    json.dump(qa, f, indent=2)
print(f"Wrote {len(qa)} gold QA pairs ->", QA_PATH)
