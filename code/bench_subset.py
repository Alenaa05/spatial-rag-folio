"""bench_subset.py — evaluate the spatial pipeline on a staged corpus dir.
Reads BENCH_DATA_DIR and BENCH_QA from environment (set by run_data_pipeline
benchmark). Writes output/subset_result.json."""
import json, os, sys
BASE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, BASE)
import agents, evaluation as E
os.environ.setdefault("SPATIAL_RAG_OUTPUT_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output", "bench_subset_index"))

from agents import Orchestrator

data_dir = os.environ["BENCH_DATA_DIR"]; qa_path = os.environ["BENCH_QA"]
pdfs = [os.path.join(data_dir, f) for f in sorted(os.listdir(data_dir))
        if f.lower().endswith(".pdf")]
agents.OUT_DIR = os.environ["SPATIAL_RAG_OUTPUT_DIR"]
os.makedirs(agents.OUT_DIR, exist_ok=True)
agents.IndexerAgent().run(agents.ParserAgent().run(pdfs)["chunks"])
gold = json.load(open(qa_path))
orch = Orchestrator()
def ask(q):
    out = orch.ask(q); r = out["result"]
    return {"status": r["status"], "answer": r.get("answer"),
            "citation": r.get("citation"),
            "retrieved_cells": out.get("retrieved_cells", [])}
res, det = E.evaluate(gold, ask, "subset")
out_dir = os.path.join(BASE, "..", "output")
json.dump({"metrics": res, "details": det},
          open(os.path.join(out_dir, "subset_result.json"), "w"), indent=2)
print("subset:", {k: res[k] for k in ("exact_match","hallucination_rate","n")})
