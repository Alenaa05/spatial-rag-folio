"""Extract one complete selected PDF using the canonical spatial parser."""
import json
import sys
from pathlib import Path
from agents import ParserAgent, DATA_DIR, OUT_DIR

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else str(Path(DATA_DIR) / "real_reports/tcs_ar_2024.pdf")
    result = ParserAgent().run([path])
    with open(Path(OUT_DIR) / "chunks.jsonl", "w", encoding="utf-8") as stream:
        for chunk in result["chunks"]:
            stream.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    print({k:v for k,v in result.items() if k != "chunks"})
