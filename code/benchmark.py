"""
benchmark.py — Performance & scalability measurement
=====================================================
Measures indexing time, memory, and query latency as the corpus grows,
by REPLICATING the test document N times (1, 5, 10, 25, 50 copies). This
gives a real scaling curve without needing 50 distinct real PDFs on hand;
swap in a folder of real reports to benchmark the true corpus.

Run:  python benchmark.py
Output: output/benchmark.json  (+ printed table)

Note on the audit's 1000-page / 500-document targets: those are stress
goals for a funded production system. This harness demonstrates the
scaling METHOD and reports honest numbers at the scales a laptop can run;
the limitation is documented rather than faked.
"""

import json
import os
import shutil
import time
import tempfile

import psutil

BASE = os.path.dirname(os.path.abspath(__file__))
import sys
sys.path.insert(0, BASE)
DATA_DIR = os.path.join(BASE, "..", "data")
OUT_DIR = os.path.join(BASE, "..", "output")
SRC_PDF = os.path.join(DATA_DIR, "novatech_annual_report_fy2024.pdf")

os.environ.setdefault("SPATIAL_RAG_OUTPUT_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output", "benchmark_index"))

from agents import ParserAgent, IndexerAgent, Orchestrator  # noqa: E402

SCALES = [1, 5, 10, 25, 50]
QUERIES = ["What was revenue from Cloud Services in FY2024?",
           "What was operating income in FY2024?",
           "What was total debt in FY2024?"]


def mem_mb():
    return psutil.Process().memory_info().rss / 1e6


def bench_scale(n_copies):
    with tempfile.TemporaryDirectory() as d:
        paths = []
        for i in range(n_copies):
            p = os.path.join(d, f"doc_{i}.pdf")
            shutil.copy(SRC_PDF, p)
            paths.append(p)

        m0 = mem_mb()
        t0 = time.perf_counter()
        parsed = ParserAgent().run(paths)
        parse_t = time.perf_counter() - t0

        t1 = time.perf_counter()
        IndexerAgent().run(parsed["chunks"])
        index_t = time.perf_counter() - t1
        peak_mem = mem_mb() - m0

        # query latency
        orch = Orchestrator()
        lats = []
        for q in QUERIES:
            t = time.perf_counter()
            orch.ask(q)
            lats.append(time.perf_counter() - t)
        return {"docs": n_copies, "chunks": parsed["n_chunks"],
                "parse_s": round(parse_t, 3),
                "index_s": round(index_t, 3),
                "index_mem_mb": round(peak_mem, 1),
                "query_latency_mean_s": round(sum(lats) / len(lats), 4),
                "query_latency_max_s": round(max(lats), 4)}


if __name__ == "__main__":
    if not os.path.exists(SRC_PDF):
        raise SystemExit("Run 00_make_test_pdf.py first.")
    results = []
    for n in SCALES:
        print(f"Benchmarking {n} document(s)...")
        r = bench_scale(n)
        results.append(r)
        print("  ", r)
    # rebuild the real single-doc index so the app still works afterwards
    Orchestrator().build([SRC_PDF])
    with open(os.path.join(OUT_DIR, "benchmark.json"), "w") as f:
        json.dump(results, f, indent=2)

    print("\n===== SCALABILITY =====")
    print(f"{'docs':>6}{'chunks':>8}{'parse_s':>10}{'index_s':>10}"
          f"{'mem_mb':>9}{'q_lat_s':>10}")
    for r in results:
        print(f"{r['docs']:>6}{r['chunks']:>8}{r['parse_s']:>10}"
              f"{r['index_s']:>10}{r['index_mem_mb']:>9}"
              f"{r['query_latency_mean_s']:>10}")
    print("Saved -> output/benchmark.json")
