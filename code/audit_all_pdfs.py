"""Rebuild each PDF independently and measure answer coverage, not just refusals.

python code/audit_all_pdfs.py --build
python code/audit_all_pdfs.py --questions output/full_audit/questions.json
"""
import argparse
import json
from pathlib import Path
import statistics
import time
import pickle

import agents
import index_store
from source_checks import numeric_values

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "full_audit"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def build_all(only=None):
    import pymupdf
    rows = []
    for path in sorted((ROOT / "data").rglob("*.pdf")):
        if only and path.name != only:
            continue
        agents.OUT_DIR = str(OUT / "indexes" / path.stem)
        Path(agents.OUT_DIR).mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        print(f"Building {path.name}", flush=True)
        row = {"pdf": path.name, "path": str(path), "sha256": index_store.digest(path)}
        try:
            with pymupdf.open(path) as pdf:
                row["pages"] = len(pdf)
                row["pages_with_text"] = sum(bool(p.get_text().strip()) for p in pdf)
            parsed = agents.ParserAgent().run([str(path)])
            parse_summary = {k: v for k, v in parsed.items() if k != "chunks"}
            print(json.dumps({"pdf": path.name, "phase": "parsed", **parse_summary}), flush=True)
            with (Path(agents.OUT_DIR) / "parsed.pkl").open("wb") as stream:
                pickle.dump(parsed["chunks"], stream)
            indexed = agents.IndexerAgent().run(parsed["chunks"])
            row["trace"] = [parse_summary, indexed]
            _, _, _, chunks = index_store.load(agents.OUT_DIR)
            cells = [c for c in chunks if c["type"] == "table_cell"]
            row.update(table_cells=len(cells), confirmed_cells=sum(c.get("xval") is True for c in cells),
                       pages_with_cells=len({c["page"] for c in cells}), status="BUILT")
        except Exception as exc:
            row.update(status="ERROR", error=f"{type(exc).__name__}: {exc}")
        row["build_seconds"] = round(time.perf_counter() - start, 3)
        rows.append(row)
        save(OUT / (path.stem + "_build.json"), row)
        save(OUT / "build_results.json", [json.loads(p.read_text(encoding="utf-8")) for p in sorted(OUT.glob("*_build.json"))])
        print(json.dumps(row, ensure_ascii=True), flush=True)
    return rows


def run_questions(path):
    cases = json.loads(Path(path).read_text(encoding="utf-8"))
    results, summaries = [], []
    for name in dict.fromkeys(c["pdf"] for c in cases):
        agents.OUT_DIR = str(OUT / "indexes" / Path(name).stem)
        engine = agents.Orchestrator()
        engine.warm_up()
        source_hash = index_store.manifest(agents.OUT_DIR)["sources"][name]["sha256"]
        current = []
        for case in [c for c in cases if c["pdf"] == name]:
            start = time.perf_counter()
            response = engine.ask(case["question"], doc_filter=name)
            result = response["result"]
            cite = result.get("citation") or {}
            cell = (response.get("retrieved_cells") or [{}])[0]
            if case.get("unsupported"):
                outcome = "PASS" if result["status"] == "REFUSED" else "WRONG"
            elif result["status"] == "REFUSED":
                outcome = "REFUSED"
            else:
                correct = (numeric_values(case["expected"]) == numeric_values(cell.get("value", ""))
                           and cite.get("doc") == name and cite.get("page") == case["page"]
                           and case["row"].lower() in cite.get("row", "").lower()
                           and result.get("cross_parser_confirmed") is True)
                outcome = "PASS" if correct else "WRONG"
            row = {**case, "source_sha256": source_hash, "outcome": outcome,
                   "seconds": round(time.perf_counter()-start, 3), "result": result}
            current.append(row)
            results.append(row)
            print(f"{name}: {outcome}: {case['question']}", flush=True)
            save(OUT / "question_results.json", results)
        supported = [r for r in current if not r.get("unsupported")]
        answered = [r for r in supported if r["outcome"] != "REFUSED"]
        summaries.append({"pdf": name, "questions": len(supported),
            "correct": sum(r["outcome"] == "PASS" for r in supported),
            "refused": sum(r["outcome"] == "REFUSED" for r in supported),
            "wrong": sum(r["outcome"] == "WRONG" for r in supported),
            "answer_precision": sum(r["outcome"] == "PASS" for r in answered)/len(answered) if answered else None,
            "unsupported_passed": sum(r["outcome"] == "PASS" for r in current if r.get("unsupported")),
            "median_seconds": round(statistics.median(r["seconds"] for r in current), 3)})
        save(OUT / "question_summary.json", summaries)
    print(json.dumps(summaries, indent=2), flush=True)
    return all(r["outcome"] == "PASS" for r in results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--questions")
    parser.add_argument("--pdf", help="Only rebuild this PDF filename")
    args = parser.parse_args()
    passed = True
    if args.build:
        rows = build_all(args.pdf)
        passed = bool(rows) and all(r["status"] == "BUILT" for r in rows)
    if args.questions:
        passed = run_questions(args.questions) and passed
    raise SystemExit(0 if passed else 1)
