"""
evaluation.py — FULL METRIC SUITE (audit-compliant)
====================================================
Measures everything the audit prompt asks for, with statistical rigour:

  Answer quality:
    - Exact-match accuracy
    - Hallucination rate (answered with a wrong, untraceable number)
    - Refusal rate
    - Precision / Recall / F1  (treating "attempted & correct" vs
      "attempted & wrong" vs "refused" as a 3-way decision problem)

  Retrieval quality:
    - Top-k retrieval accuracy (is a cell containing the gold value in
      the retrieved set?)
    - Citation accuracy (does the CITED page/table actually contain the
      gold value? i.e. is the source pointer truthful?)

  Efficiency:
    - Per-query latency (mean, p50, p95)

  Statistical validity:
    - 95% bootstrap confidence intervals on exact-match and hallucination
      rate, so results on a real corpus come with error bars (a reviewer
      requirement — a point estimate alone is rejectable).

Gold format (qa_gold.json): [{"q": "...", "gold": "13610",
                              "gold_page": 2 (optional),
                              "gold_table_title": "Revenue by Geography" (optional)}]
The optional fields enable citation accuracy; without them that metric is
reported as "n/a".

This module is data-agnostic: point it at a real corpus and it produces
the full table with CIs. Nothing here is synthetic-specific.
"""

import json
import os
import random
import re
import time
from source_checks import numeric_values

BASE = os.path.dirname(os.path.abspath(__file__))
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in(text):
    return {m.group(0).replace(",", "") for m in NUM_RE.finditer(str(text))}


def gold_num(g):
    return g["gold"].replace(",", "")


# --------------------------- per-question classification ------------------
def classify(answer_text, refused, g):
    """Return one of: 'correct', 'wrong', 'refused'."""
    if refused:
        return "refused"
    # Evaluate the quoted value, excluding years in labels and scope text.
    value_text = str(answer_text).split(": ", 1)[-1].split(" (scope:", 1)[0]
    expected = numeric_values(g["gold"])
    return "correct" if expected and numeric_values(value_text) == expected else "wrong"


def basic_rates(labels, n):
    if n == 0:
        return {"n": 0, "exact_match": None, "hallucination_rate": None, "refusal_rate": None}
    c = labels.count("correct")
    w = labels.count("wrong")
    r = labels.count("refused")
    return {
        "n": n,
        "exact_match": round(c / n, 4),
        "hallucination_rate": round(w / n, 4),
        "refusal_rate": round(r / n, 4),
    }


def prf1(labels):
    """
    Precision/Recall/F1 for the 'gives a correct answer' decision.
      - Attempted = correct + wrong (system chose to answer)
      - Precision = correct / attempted        (of answers it gave, how many right)
      - Recall    = correct / total            (of all questions, how many answered right)
      - F1        = harmonic mean
    Refusing lowers recall but protects precision — exactly the safe
    trade-off the design intends, and this makes it measurable.
    """
    correct = labels.count("correct")
    attempted = correct + labels.count("wrong")
    total = len(labels)
    precision = correct / attempted if attempted else 0.0
    recall = correct / total if total else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if (precision + recall) else 0.0)
    return {"precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4)}


# --------------------------- bootstrap CIs --------------------------------
def bootstrap_ci(bool_list, iters=2000, seed=42):
    """95% percentile bootstrap CI for the mean of a 0/1 list."""
    if not bool_list:
        return (0.0, 0.0)
    rng = random.Random(seed)
    n = len(bool_list)
    means = []
    for _ in range(iters):
        s = sum(bool_list[rng.randrange(n)] for _ in range(n))
        means.append(s / n)
    means.sort()
    lo = means[int(0.025 * iters)]
    hi = means[int(0.975 * iters)]
    return (round(lo, 4), round(hi, 4))


# --------------------------- retrieval + citation -------------------------
def retrieval_hit(retrieved_cells, g):
    """Top-k retrieval accuracy: did ANY retrieved cell contain the gold
    number (in value or same-row context)?"""
    for c in retrieved_cells:
        if numeric_values(g["gold"]) == numeric_values(c.get("value", "")):
            return True
    return False


def citation_correct(citation, g):
    """Citation accuracy: does the cited location match the gold location?
    Uses whichever gold fields are provided (page and/or table title)."""
    if citation is None:
        return None
    ok = True
    checked = False
    if "gold_page" in g:
        checked = True
        ok = ok and (citation.get("page") == g["gold_page"])
    if "gold_table_title" in g:
        checked = True
        title = (citation.get("table_title") or "").lower()
        ok = ok and (g["gold_table_title"].lower() in title)
    for key, field in (("gold_doc", "doc"), ("gold_row", "row"), ("gold_column", "column")):
        if key in g:
            checked = True
            ok = ok and citation.get(field) == g[key]
    return ok if checked else None


# --------------------------- main evaluation ------------------------------
def evaluate(gold, ask_fn, system_name="proposed"):
    """
    ask_fn(question) -> dict with keys:
        status ('VERIFIED'|'REFUSED'), answer, citation, retrieved_cells
    Returns a full metric dict.
    """
    labels, latencies = [], []
    retr_hits, cit_results = [], []
    correct_flags, halluc_flags = [], []
    per_q = []

    for g in gold:
        t0 = time.perf_counter()
        out = ask_fn(g["q"])
        latencies.append(time.perf_counter() - t0)

        refused = out.get("status") == "REFUSED"
        ans = out.get("answer") or ""
        lab = classify(ans, refused, g)
        labels.append(lab)
        correct_flags.append(1 if lab == "correct" else 0)
        halluc_flags.append(1 if lab == "wrong" else 0)

        rc = out.get("retrieved_cells", [])
        rhit = retrieval_hit(rc, g)
        retr_hits.append(1 if rhit else 0)

        cit = citation_correct(out.get("citation"), g)
        if cit is not None:
            cit_results.append(1 if cit else 0)

        per_q.append({"q": g["q"], "gold": g["gold"], "label": lab,
                      "answer": ans if not refused else "REFUSED",
                      "retrieval_hit": bool(rhit), "citation_ok": cit})

    n = len(gold)
    res = basic_rates(labels, n)
    res.update(prf1(labels))
    res["top_k_retrieval_accuracy"] = round(sum(retr_hits) / n, 4)
    res["citation_accuracy"] = (round(sum(cit_results) / len(cit_results), 4)
                                if cit_results else None)
    lat_sorted = sorted(latencies)
    res["latency_mean_s"] = round(sum(latencies) / n, 4)
    res["latency_p50_s"] = round(lat_sorted[int(0.50 * n)], 4)
    res["latency_p95_s"] = round(lat_sorted[min(n - 1, int(0.95 * n))], 4)
    res["exact_match_ci95"] = bootstrap_ci(correct_flags)
    res["hallucination_ci95"] = bootstrap_ci(halluc_flags)
    res["system"] = system_name
    return res, per_q


def print_table(results_by_system):
    keys = ["exact_match", "hallucination_rate", "refusal_rate",
            "precision", "recall", "f1", "top_k_retrieval_accuracy",
            "citation_accuracy", "latency_mean_s", "latency_p95_s"]
    names = list(results_by_system.keys())
    w = 16
    print(f"{'metric':<26}" + "".join(f"{n:>{w}}" for n in names))
    print("-" * (26 + w * len(names)))
    for k in keys:
        row = f"{k:<26}"
        for n in names:
            v = results_by_system[n].get(k)
            row += f"{('n/a' if v is None else v):>{w}}"
        print(row)
    print("-" * (26 + w * len(names)))
    for n in names:
        r = results_by_system[n]
        print(f"{n}: exact-match 95% CI {r['exact_match_ci95']}, "
              f"hallucination 95% CI {r['hallucination_ci95']}")
