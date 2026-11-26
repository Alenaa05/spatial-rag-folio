"""Conservative checks for one quoted source fact, independent of retrieval scores."""
from decimal import Decimal
import re
import unicodedata


def numeric_values(text):
    """Retain sign and percent; 100, -100 and 100% are different facts."""
    text = str(text).replace("−", "-").replace("–", "-")
    pattern = r"(?<![\w.])\(?\s*[+-]?\s*\d[\d,]*(?:\.\d+)?\s*%?\s*\)?"
    values = []
    for match in re.finditer(pattern, text):
        token = match.group().strip()
        negative = token.startswith("(") and token.endswith(")")
        percent = "%" in token
        number = Decimal(re.sub(r"[\s,%()]", "", token))
        if negative:
            number = -abs(number)
        values.append((number, percent))
    return values


def text_words(text):
    return set(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", str(text)).lower()))


def printed_scopes(text):
    """Reporting bases explicitly named in a statement or section heading."""
    return {basis.lower() for groups in re.findall(
        r"(?im)^\s*(standalone|consolidated)\b|"
        r"(?:results of operations|cash flows|financial statements)\s*\((standalone|consolidated)\)",
        text[:1500]) for basis in groups if basis}


def effective_unit(cell):
    row = str(cell.get("row_label", ""))
    if re.search(r"\bheadcount\b|\bnumber of (?:employees|workers|people|branches|customers|shares)\b", row, re.I):
        return "count"
    if "%" in str(cell.get("value", "")) + str(cell.get("col_label", "")):
        return "%"
    return str(cell.get("unit", ""))


def spatial_confirmation(page, cell, words=None):
    """Confirm the value and label inside their actual PDF regions."""
    import pymupdf
    words = page.get_text("words") if words is None else words
    def read_box(box, source_page=None):
        source_page = page if source_page is None else source_page
        source_words = words if source_page.number == page.number else source_page.get_text("words")
        if not box or len(box) != 4:
            return ""
        rect = pymupdf.Rect(box)
        if rect.is_empty or rect.is_infinite or not source_page.rect.contains(rect):
            return ""
        # Centre-based selection avoids clipping glyph ascenders at row borders.
        return " ".join(w[4] for w in source_words
                        if rect.x0 - 1 <= (w[0] + w[2]) / 2 <= rect.x1 + 1
                        and rect.y0 - 1 <= (w[1] + w[3]) / 2 <= rect.y1 + 1)
    value_text = read_box(cell.get("cell_bbox"))
    expected = numeric_values(cell.get("value", ""))
    actual = numeric_values(value_text)
    value_ok = len(expected) == 1 and expected == actual
    row_text = read_box(cell.get("row_label_bbox"))
    label_words = text_words(cell.get("row_label", ""))
    label_ok = bool(label_words) and label_words <= text_words(row_text)
    header_page_no = cell.get("column_page", page.number + 1)
    header_page = page.parent[header_page_no - 1] if 1 <= header_page_no <= len(page.parent) else page
    header_text = read_box(cell.get("column_bbox"), header_page)
    if cell.get("column_context_bbox"):
        header_text = read_box(cell["column_context_bbox"], header_page) + " " + header_text
    header_words = text_words(cell.get("col_label", ""))
    header_ok = bool(header_words) and header_words <= text_words(header_text)
    if ("*" in str(cell.get("col_label", ""))) != ("*" in header_text):
        header_ok = False
    unit = effective_unit(cell).lower()
    unit_ok = not unit or unit in {"count", "%"}
    if unit and unit not in {"count", "%"}:
        table = cell.get("table_bbox", [])
        if len(table) == 4:
            unit_page_no = cell.get("unit_page", page.number + 1)
            unit_page = page.parent[unit_page_no - 1] if 1 <= unit_page_no <= len(page.parent) else page
            note = read_box(cell.get("unit_bbox") or [table[0], max(0, table[1] - 18), table[2], table[1] + 1], unit_page).lower()
            scales = re.findall(r"crore|lakh|thousand|million|billion", unit)
            unit_ok = bool(scales) and all(s in note for s in scales)
            if "₹" in unit or "inr" in unit:
                unit_ok = unit_ok and bool(re.search(r"₹|`|\binr\b|\brs\b|rupee", note))
    return {"value": value_ok, "row": label_ok, "column": header_ok, "unit": unit_ok,
            "value_text": value_text, "row_text": row_text, "column_text": header_text}


def strict_reason(question, cell, candidates, period_tokens, word_tokens):
    q = str(question).strip()
    if not q or len(q) > 2000:
        return "Enter one question of at most 2,000 characters."
    if re.search(r"\b(?:q[05-9]|q\d{2,}|forecast|predict|why|explain|calculate|compute|sum|average|difference|subtract|divide|multiply|combined|plus|minus|compare|change|increase|decrease|convert)\b", q, re.I):
        return "This question requests an unsupported period, explanation, or calculation. Ask for one reported table value."
    if len(re.findall(r"\?", q)) > 1:
        return "Ask one question about one table value at a time."
    own = " ".join(str(cell.get(f, "")) for f in ("row_label", "col_label", "row_context"))
    boilerplate = {"the", "of", "a", "an", "and", "as", "on", "at", "for", "from", "to", "in", "company", "total"}
    date_words = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"}
    required_row_words = {w for w in word_tokens(cell.get("row_label", ""))
                          if w not in boilerplate | date_words and not re.fullmatch(r"\d+(?:st|nd|rd|th)?|fy\d+|q[1-4]", w)}
    if not required_row_words <= set(word_tokens(q)):
        return "The closest row has qualifiers missing from the question. Ask for the exact row label and period."
    months = r"january|february|march|april|may|june|july|august|september|october|november|december"
    date_pattern = rf"\b({months})\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*,?\s*((?:19|20)\d{{2}})\b"
    # Normalize the equally common day-month-year spelling.
    reverse_date = rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({months})\s*,?\s*((?:19|20)\d{{2}})\b"
    q_dates = re.sub(reverse_date, r"\2 \1 \3", q, flags=re.I)
    own_dates = re.sub(reverse_date, r"\2 \1 \3", own, flags=re.I)
    requested_dates = {(m.lower(), int(d), int(y)) for m, d, y in re.findall(date_pattern, q_dates, re.I)}
    source_dates = {(m.lower(), int(d), int(y)) for m, d, y in re.findall(date_pattern, own_dates, re.I)}
    if requested_dates and not requested_dates <= source_dates:
        return "The exact requested date is not established by the source row and column."
    requested_months = set(re.findall(rf"\b(?:{months})\b", q.lower()))
    if requested_months and not requested_months <= set(re.findall(rf"\b(?:{months})\b", own.lower())):
        return "The requested month is not established by the source."
    if re.search(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b", q):
        return "Use the date exactly as printed in the table, with the month written out."
    periods = period_tokens(q)
    if not periods and re.search(r"\b(?:latest|current|previous|last|this|next)\b", q, re.I):
        return "Specify an explicit year or quarter; relative periods cannot be inferred safely."
    own_periods = period_tokens(own)
    if periods and not periods <= own_periods:
        return "The requested period is not established by the cited row and column."
    if len({p for p in periods if p.startswith("y")}) > 1:
        return "Ask for one period at a time."
    # A table title cannot overrule a conflicting row/column year.
    if periods and {p for p in own_periods if p.startswith("y")} != {p for p in periods if p.startswith("y")}:
        return "The source cell has an ambiguous or different period."
    scopes = {"standalone", "consolidated"} & set(word_tokens(q))
    source_scope = str(cell.get("statement_scope", "")).lower()
    if scopes and (len(scopes) != 1 or not all(s in source_scope for s in scopes)):
        return "The requested standalone/consolidated basis is not established by the source."
    requested_unit = re.findall(r"\b(?:crore|lakh|thousand|million|billion)\b", q.lower())
    unit = (effective_unit(cell) + " " + str(cell.get("value", ""))).lower()
    if requested_unit and (len(set(requested_unit)) != 1 or requested_unit[0] not in unit):
        return "The requested unit is not established by the source; unit conversions are unsupported."
    currencies = {"usd": r"\bUSD\b|US\$", "inr": r"\bINR\b|₹|\brupees?\b", "eur": r"\bEUR\b|€", "gbp": r"\bGBP\b|£"}
    source_units = unit.replace("₹", "inr").replace("€", "eur").replace("£", "gbp")
    for currency, pattern in currencies.items():
        if re.search(pattern, q, re.I) and currency not in source_units:
            return "The requested currency is not established by the source."
    wants_percent = bool(re.search(r"%|\b(?:percent|percentage|margin|growth|rate)\b", q, re.I))
    source_percent = "%" in str(cell.get("value", "")) + str(cell.get("col_label", ""))
    if wants_percent != source_percent:
        return "The question and source disagree about percentage versus amount."
    if "total" in q.lower().split() and "total" not in own.lower().split():
        # Total must bind to this fact, never to a different retrieved row.
        return "The cited fact is not explicitly labelled as a total."
    if not numeric_values(cell.get("value", "")) or len(numeric_values(cell.get("value", ""))) != 1:
        return "The source does not contain one unambiguous numeric value."
    # Do not choose silently between conflicting versions of the same fact.
    for other in candidates:
        if other is cell or other.get("type") != "table_cell":
            continue
        other_percent = "%" in str(other.get("value", "")) + str(other.get("col_label", ""))
        if other_percent != source_percent:
            continue
        if set(word_tokens(other.get("row_label", ""))) != set(word_tokens(cell.get("row_label", ""))):
            continue
        if periods and not periods <= period_tokens(" ".join(str(other.get(f, "")) for f in ("col_label", "row_label", "row_context"))):
            continue
        other_scope = str(other.get("statement_scope") or other.get("table_title", "")).lower()
        if scopes and not all(s in other_scope for s in scopes):
            continue
        if "reported" in q.lower() and "*" in other.get("col_label", ""):
            continue
        if numeric_values(other.get("value", "")) != numeric_values(cell.get("value", "")):
            return "Multiple values match this fact. Specify the PDF page, period, and reported or adjusted basis."
    return ""
