"""
run_pipeline.py — one command to run everything
================================================
  python run_pipeline.py build            # parse PDFs in data/ + build index
  python run_pipeline.py ask "question"   # ask one question (shows agent trace)
  python run_pipeline.py eval             # baseline vs multi-agent on qa_gold.json
"""

import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
DATA_DIR = os.path.join(BASE, "..", "data")
OUT_DIR = os.path.join(BASE, "..", "output")
QA_FILE = os.path.join(BASE, "..", "qa_gold.json")

from agents import Orchestrator, EmbeddingBackend, numbers_in  # noqa: E402


def cmd_build(path=None):
    path = path or os.path.join(DATA_DIR, "real_reports", "tcs_ar_2024.pdf")
    for entry in Orchestrator().build([path]):
        print(entry)



def cmd_ask(question):
    out = Orchestrator().ask(question)
    print("\nQ:", question)
    print("-" * 60)
    for step in out["trace"]:
        print(f"[{step['agent']}] " +
              ", ".join(f"{k}={v}" for k, v in step.items() if k != "agent"))
    r = out["result"]
    print("-" * 60)
    if r["status"] == "VERIFIED":
        c = r["citation"]
        print(f"ANSWER    : {r['answer']}")
        print("CHECKS    : source value, row, column and unit verified")
        print(f"SOURCE    : {c['doc']}, page {c['page']}, "
              f"Table {c['table_id']} '{c['table_title']}', "
              f"row '{c['row']}', column '{c['column']}', bbox {c['table_bbox']}")
    else:
        print(f"REFUSED   : {r['reason']}")


# --------------------- baseline (naive RAG) for eval ---------------------
def build_baseline():
    import faiss
    import pdfplumber
    texts = []
    for f in sorted(os.listdir(DATA_DIR)):
        if not f.lower().endswith(".pdf"):
            continue
        with pdfplumber.open(os.path.join(DATA_DIR, f)) as pdf:
            full = "\n".join((p.extract_text() or "") for p in pdf.pages)
        for i in range(0, len(full), 500):
            texts.append(full[i:i + 500])
    backend = EmbeddingBackend(
        corpus=texts,
        persist_path=os.path.join(OUT_DIR, "tfidf_baseline.pkl"))
    emb = backend.encode(texts)
    index = faiss.IndexFlatIP(emb.shape[1])
    index.add(emb)
    return index, texts, backend


def baseline_answer(q, index, texts, backend):
    qv = backend.encode([q])
    _, ids = index.search(qv, 4)
    ctx = texts[ids[0][0]]
    for sent in re.split(r"[.\n]", ctx):
        if re.search(r"\d", sent):
            return sent.strip()
    return ctx[:200]


def score(answers, gold, refusals=None):
    n = len(gold); em = hall = ref = 0
    for i, (ans, g) in enumerate(zip(answers, gold)):
        if refusals and refusals[i]:
            ref += 1; continue
        nums = numbers_in(ans)
        if g["gold"] in nums:
            em += 1
        elif nums:
            hall += 1
    return {"exact_match": round(em / n, 3),
            "hallucination_rate": round(hall / n, 3),
            "refusal_rate": round(ref / n, 3), "n": n}


def _proposed_ask_fn(hybrid):
    orch = Orchestrator()
    def fn(q):
        out = orch.ask(q, hybrid=hybrid)
        r = out["result"]
        return {"status": r["status"],
                "answer": r.get("answer"),
                "citation": r.get("citation"),
                "retrieved_cells": out.get("retrieved_cells", [])}
    return fn


def _baseline_ask_fn():
    idx, texts, backend = build_baseline()
    def fn(q):
        ans = baseline_answer(q, idx, texts, backend)
        # baseline has no grounding: it always "answers", never refuses,
        # and exposes no verifiable citation or structured cells.
        return {"status": "VERIFIED", "answer": ans,
                "citation": None, "retrieved_cells": []}
    return fn


def cmd_eval():
    import evaluation as E
    import agents
    agents.OUT_DIR = os.path.join(OUT_DIR, "evaluation_index")
    os.makedirs(agents.OUT_DIR, exist_ok=True)
    Orchestrator().build([os.path.join(DATA_DIR, "novatech_annual_report_fy2024.pdf")])
    gold = json.load(open(QA_FILE))
    print(f"Loaded {len(gold)} gold QA pairs\n")

    print("--- BASELINE (naive RAG) ---")
    res_b, det_b = E.evaluate(gold, _baseline_ask_fn(), "baseline")
    print("--- ABLATION: spatial, dense-only ---")
    res_d, det_d = E.evaluate(gold, _proposed_ask_fn(hybrid=False), "dense_only")
    print("--- PROPOSED: spatial, hybrid+rerank ---")
    res_p, det_p = E.evaluate(gold, _proposed_ask_fn(hybrid=True), "proposed")

    print()
    E.print_table({"baseline": res_b, "dense_only": res_d, "proposed": res_p})

    out = {"baseline": res_b, "dense_only": res_d, "proposed": res_p,
           "details": {"baseline": det_b, "dense_only": det_d,
                       "proposed": det_p}}
    with open(os.path.join(OUT_DIR, "eval_full.json"), "w") as f:
        json.dump(out, f, indent=2)
    # keep the simple file the dashboard already reads
    simple = {"baseline": {k: res_b[k] for k in ("exact_match","hallucination_rate","refusal_rate")},
              "dense_only": {k: res_d[k] for k in ("exact_match","hallucination_rate","refusal_rate")},
              "proposed": {k: res_p[k] for k in ("exact_match","hallucination_rate","refusal_rate")},
              "details": [{"q": a["q"], "gold": a["gold"],
                           "baseline": b["answer"], "dense_only": c["answer"],
                           "proposed": a["answer"]}
                          for a, b, c in zip(det_p, det_b, det_d)]}
    with open(os.path.join(OUT_DIR, "eval_details.json"), "w") as f:
        json.dump(simple, f, indent=2)
    print("\nFull metrics -> output/eval_full.json")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cmd = sys.argv[1]
    if cmd == "build":
        cmd_build(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "ask":
        cmd_ask(" ".join(sys.argv[2:]) or "What was total debt in FY2024?")
    elif cmd == "eval":
        cmd_eval()
    else:
        raise SystemExit(__doc__)
