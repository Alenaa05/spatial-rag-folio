"""Prepare all production annual reports with reusable per-document caches."""

import argparse
import json
import os
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
sys.path.insert(0, str(BASE))

os.environ.setdefault("SPATIAL_RAG_OUTPUT_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output", "prepare_all_reports_index"))

from agents import IndexerAgent, ParserAgent  # noqa: E402

REPORT_DIR = ROOT / "data" / "real_reports"
OUT_DIR = Path(os.environ["SPATIAL_RAG_OUTPUT_DIR"])
CACHE_DIR = OUT_DIR / "corpus_cache"
REPORTS = [
    "hcltech_ar_2024.pdf",
    "hdfc_bank_ar_2024.pdf",
    "infosys_ar_2024.pdf",
    "tcs_ar_2024.pdf",
    "wipro_ar_2024.pdf",
]


def parse_one(name):
    path = REPORT_DIR / name
    result = ParserAgent().run([str(path)])
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"{path.stem}.pkl"
    with cache_path.open("wb") as stream:
        pickle.dump(result["chunks"], stream)
    return name, cache_path, {k: v for k, v in result.items() if k != "chunks"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reuse-cache", action="store_true",
        help="rebuild only the combined index from verified per-report caches",
    )
    args = parser.parse_args()
    missing = [name for name in REPORTS if not (REPORT_DIR / name).exists()]
    if missing:
        raise SystemExit(f"Missing reports: {missing}")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if args.reuse_cache:
        completed = {
            name: CACHE_DIR / f"{Path(name).stem}.pkl" for name in REPORTS
        }
        missing_cache = [name for name, path in completed.items()
                         if not path.exists()]
        if missing_cache:
            raise SystemExit(f"Missing caches: {missing_cache}")
    else:
        completed = {}
        # Three workers balance elapsed time against memory use on ordinary PCs.
        with ProcessPoolExecutor(max_workers=3) as pool:
            futures = {pool.submit(parse_one, name): name for name in REPORTS}
            for future in as_completed(futures):
                name, cache_path, summary = future.result()
                completed[name] = cache_path
                print(json.dumps({"report": name, **summary}), flush=True)

    chunks = []
    for name in REPORTS:
        with completed[name].open("rb") as stream:
            chunks.extend(pickle.load(stream))
    indexed = IndexerAgent().run(chunks)
    print(json.dumps({"combined_chunks": len(chunks), "index": indexed}), flush=True)


if __name__ == "__main__":
    main()
