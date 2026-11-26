"""
run_data_pipeline.py — one command per pipeline stage
======================================================
  python run_data_pipeline.py acquire-sec   [--companies 50 --per-form 3]
  python run_data_pipeline.py acquire-ir    [--per-company 3]
  python run_data_pipeline.py build         # validate + dedup + manifest + diversity
  python run_data_pipeline.py benchmark     # SEC-only vs global subset comparison

Stage outputs land in:
  data/raw/        acquired files + per-source manifests
  data/accepted/   validated, deduplicated corpus
  output/          dataset_manifest.jsonl, rejects.jsonl,
                   diversity_report.json, subset_benchmark.json

NOTE (network): acquisition stages require open internet access to
sec.gov and company IR domains. In a restricted sandbox they will fail
with a clear message; run them on an unrestricted machine.
"""

import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
RAW = os.path.join(BASE, "..", "data", "raw")
ACCEPTED = os.path.join(BASE, "..", "data", "accepted")
OUT = os.path.join(BASE, "..", "output")


def load_raw_manifests():
    rows = []
    for name in ("_sec_manifest.json", "_ir_manifest.json"):
        p = os.path.join(RAW, name)
        if os.path.exists(p):
            rows += json.load(open(p))
    return rows


def cmd_acquire_sec(a):
    from data_pipeline import sec_edgar
    os.makedirs(RAW, exist_ok=True)
    m = sec_edgar.acquire(RAW, companies=a.companies, per_form=a.per_form)
    json.dump(m, open(os.path.join(RAW, "_sec_manifest.json"), "w"), indent=2)
    print(f"SEC: {len(m)} filings acquired.")


def cmd_acquire_ir(a):
    from data_pipeline import ir_scraper
    os.makedirs(RAW, exist_ok=True)
    m = ir_scraper.acquire(RAW, per_company=a.per_company)
    json.dump(m, open(os.path.join(RAW, "_ir_manifest.json"), "w"), indent=2)
    print(f"IR: {len(m)} reports acquired.")


def cmd_build(a):
    from data_pipeline.validate_build import build_dataset, diversity_report
    raw = load_raw_manifests()
    if not raw:
        raise SystemExit("No raw manifests found — run acquire-sec / "
                         "acquire-ir first (requires internet).")
    accepted, rejected = build_dataset(raw, ACCEPTED, OUT)
    rep = diversity_report(accepted)
    json.dump(rep, open(os.path.join(OUT, "diversity_report.json"), "w"),
              indent=2)
    print("\n=========== DIVERSITY / QUOTA AUDIT ===========")
    for k, v in rep["quota_status"].items():
        print(f"  {k:<12} required {v['required']:>4}   "
              f"have {v['have']:>4}   {v['status']}")
    print(f"  currencies detected: {rep['n_currencies']}   "
          f"OCR-flagged: {rep['ocr_flagged']}")
    print("Full report -> output/diversity_report.json")


def cmd_benchmark(a):
    """Run the existing spatial-RAG evaluation separately on the SEC-only
    subset and the global subset of the ACCEPTED corpus, using each
    subset's own qa file (qa_gold_sec.json / qa_gold_global.json)."""
    import shutil
    import subprocess
    man_p = os.path.join(OUT, "dataset_manifest.jsonl")
    if not os.path.exists(man_p):
        raise SystemExit("Run `build` first.")
    rows = [json.loads(l) for l in open(man_p)]
    subsets = {"sec": [r for r in rows if r["source"] == "SEC"],
               "global": [r for r in rows if r["source"] != "SEC"]}
    results = {}
    live_data = os.path.join(BASE, "..", "data")
    for name, subset in subsets.items():
        pdfs = [r for r in subset
                if r["dataset_path"].lower().endswith(".pdf")]
        qa = os.path.join(BASE, "..", f"qa_gold_{name}.json")
        if not pdfs or not os.path.exists(qa):
            results[name] = {"status": "SKIPPED",
                             "reason": ("no PDF documents in subset"
                                        if not pdfs else f"missing {qa}")}
            print(f"[{name}] skipped: {results[name]['reason']}")
            continue
        # stage subset into a scratch corpus dir and evaluate
        scratch = os.path.join(live_data, f"_bench_{name}")
        shutil.rmtree(scratch, ignore_errors=True)
        os.makedirs(scratch)
        for r in pdfs:
            shutil.copy(r["dataset_path"], scratch)
        env = dict(os.environ, BENCH_DATA_DIR=scratch, BENCH_QA=qa)
        print(f"[{name}] evaluating {len(pdfs)} PDFs ...")
        subprocess.run([sys.executable,
                        os.path.join(BASE, "bench_subset.py")], env=env,
                       check=True)
        results[name] = json.load(open(os.path.join(OUT, "subset_result.json")))
    json.dump(results, open(os.path.join(OUT, "subset_benchmark.json"), "w"),
              indent=2)
    print("Comparison -> output/subset_benchmark.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("acquire-sec")
    s1.add_argument("--companies", type=int, default=50)
    s1.add_argument("--per-form", type=int, default=3)
    s2 = sub.add_parser("acquire-ir")
    s2.add_argument("--per-company", type=int, default=3)
    sub.add_parser("build")
    sub.add_parser("benchmark")
    a = ap.parse_args()
    {"acquire-sec": cmd_acquire_sec, "acquire-ir": cmd_acquire_ir,
     "build": cmd_build, "benchmark": cmd_benchmark}[a.cmd](a)
