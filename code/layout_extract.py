"""Conservative spatial extraction for spreads and typographic KPI cards."""
import re


def bbox(words):
    return [min(w["x0"] for w in words), min(w["top"] for w in words),
            max(w["x1"] for w in words), max(w["bottom"] for w in words)]


def text_lines(words, tolerance=2):
    lines = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        match = next((line for line in reversed(lines[-4:])
                      if abs(line[0]["top"] - word["top"]) <= tolerance), None)
        if match is None:
            lines.append([word])
        else:
            match.append(word)
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def page_regions(page):
    """Split only evidenced two-page spreads; preserve original coordinates.

    Landscape tables alone are insufficient evidence. Require consecutive
    printed page numbers near opposite outer corners of the bottom margin.
    """
    if page.width < page.height * 1.3:
        return [page]
    footers = [w for w in page.extract_words()
               if w["top"] > page.height * .93 and re.fullmatch(r"\d{1,4}", w["text"])]
    if footers:
        bottom_line = max(w["top"] for w in footers)
        footers = [w for w in footers if abs(w["top"] - bottom_line) < 3]
    left = [w for w in footers if w["x0"] < page.width * .12]
    right = [w for w in footers if w["x0"] > page.width * .88]
    if len(left) != 1 or len(right) != 1 or int(right[0]["text"]) != int(left[0]["text"]) + 1:
        return [page]
    return [page.crop((0, 0, page.width / 2, page.height)),
            page.crop((page.width / 2, 0, page.width, page.height))]


def visual_kpi_chunks(page, page_no, first_id, doc):
    """Extract repeated large-value/small-caption cards, without table rules.

    A current-period highlights panel must name its reporting period. We do
    not apply an annual-report date to arbitrary prose, charts or history.
    Caption and value boxes must be unambiguous and independently readable.
    """
    words = page.extract_words(extra_attrs=["size"])
    lines = text_lines(words)
    page_text = " ".join(" ".join(w["text"] for w in line) for line in lines)
    headings = [w for w in words if w["size"] >= 18 and
                re.fullmatch(r"(?:performance|financial|operational|highlights)", w["text"], re.I)]
    if not headings or not any(w["text"].lower() == "highlights" for w in headings):
        return []
    period_words = [w for w in words if w["top"] < page.height * .12 and
                    re.fullmatch(r"(?:FY)?20\d{2}[-/]\d{2}", w["text"], re.I)]
    if len(period_words) != 1:
        return []
    period = period_words[0]
    # More than one body period means these may be historical comparisons.
    other_years = [w for w in words if w is not period and
                   re.search(r"\b(?:FY\s*)?20\d{2}(?:[-/]\d{2})?\b", w["text"], re.I)]
    if other_years:
        return []
    numbers = [w for w in words if w["size"] >= 16 and w["top"] > max(h["bottom"] for h in headings)
               and re.fullmatch(r"\(?[+-]?\d[\d,]*(?:\.\d+)?%?\)?", w["text"])]
    cards = []
    for number in numbers:
        # Do not conflate multiple figures or attach a neighbour's caption.
        neighbours = [n for n in numbers if n is not number and abs(n["top"] - number["top"]) < 8]
        right_edge = min([n["x0"] - 18 for n in neighbours if n["x0"] > number["x0"]] or [number["x0"] + 250])
        label_lines = []
        for line in lines:
            candidates = [w for w in line if number["bottom"] <= w["top"] <= number["bottom"] + 22
                          and number["x0"] - 16 <= w["x0"] < right_edge and w["size"] <= number["size"] * .65]
            if candidates and abs(candidates[0]["x0"] - number["x0"]) <= 18:
                label_lines.append(candidates)
        if len(label_lines) != 1:
            continue
        caption = label_lines[0]
        label = " ".join(w["text"] for w in caption)
        if not re.search(r"[A-Za-z]", label) or re.search(r"\d", label) or len(label) > 100:
            continue
        inline = [w for w in words if abs((w["top"] + w["bottom"]) / 2 - (number["top"] + number["bottom"]) / 2) < 8
                  and number["x0"] - 18 <= w["x0"] < right_edge]
        scales = [w for w in inline if re.fullmatch(r"crores?|lakhs?|millions?|billions?", w["text"], re.I)]
        unit = ""
        if len(scales) > 1:
            continue
        if scales:
            unit = scales[0]["text"].lower().rstrip("s")
            if any(w["text"] in {"`", "₹", "INR", "Rs."} for w in inline):
                unit = "₹ " + unit
        elif "%" in number["text"]:
            unit = "%"
        # A bare count is retained without inventing a missing unit.
        cards.append({"type": "table_cell", "doc": doc, "page": page_no,
                      "table_id": first_id + len(cards), "table_title": "Performance Highlights",
                      "source_table_title": "Performance Highlights", "statement_scope": "",
                      "table_bbox": bbox([number, *caption]), "cell_bbox": bbox([number]),
                      "row_label_bbox": bbox(caption), "column_bbox": bbox([period]),
                      "column_page": page_no, "col_label": period["text"],
                      "row_label": label, "value": number["text"], "unit": unit,
                      "unit_bbox": bbox(inline), "unit_page": page_no,
                      "row_context": "Performance Highlights", "atomic": True,
                      "extraction_method": "visual_kpi",
                      "text": f"Performance Highlights: {label}, {period['text']}: {number['text']} {unit}"})
    # A lone decorative number is not a data panel.
    return cards if len(cards) >= 3 else []
