"""Publish an index from canonical extracted chunks with source provenance."""
import json
from pathlib import Path
from agents import IndexerAgent, OUT_DIR

if __name__ == "__main__":
    with open(Path(OUT_DIR) / "chunks.jsonl", encoding="utf-8") as stream:
        chunks = [json.loads(line) for line in stream if line.strip()]
    if len({c.get("doc") for c in chunks}) != 1 or not all(c.get("source_sha256") for c in chunks):
        raise SystemExit("Run 02_spatial_extract.py for one report first.")
    print(IndexerAgent().run(chunks))
