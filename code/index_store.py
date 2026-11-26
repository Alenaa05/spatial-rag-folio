"""Publish complete immutable indexes; never pair metadata with other vectors."""
import hashlib
import json
import os
from pathlib import Path
import pickle
import uuid


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def manifest(out_dir):
    with open(Path(out_dir) / "index_manifest.json", encoding="utf-8") as stream:
        result = json.load(stream)
    if result.get("schema") != 2:
        raise ValueError("This index predates source integrity checks. Prepare the report again.")
    return result


def publish(out_dir, chunks, index, backend):
    import faiss
    out = Path(out_dir)
    generation = uuid.uuid4().hex
    folder = out / "indexes" / generation
    folder.mkdir(parents=True)
    faiss.write_index(index, str(folder / "index.faiss"))
    with (folder / "meta.pkl").open("wb") as stream:
        pickle.dump(chunks, stream)
    if backend.kind == "tfidf":
        with (folder / "tfidf.pkl").open("wb") as stream:
            pickle.dump(backend.model, stream)
    sources = {}
    for chunk in chunks:
        if chunk.get("source_path"):
            record = {"path": chunk["source_path"], "sha256": chunk["source_sha256"]}
            if chunk["doc"] in sources and sources[chunk["doc"]] != record:
                raise ValueError("Different PDFs have the same document name.")
            sources[chunk["doc"]] = record
    # Check the PDFs again in case a source changed during extraction/embedding.
    for record in sources.values():
        if digest(record["path"]) != record["sha256"]:
            raise ValueError("Source changed during preparation. Prepare again.")
    data_root = Path(__file__).resolve().parent.parent / "data"
    documents = [os.path.relpath(r["path"], data_root).replace("\\", "/")
                 for r in sources.values()]
    record = {"schema": 2, "generation": generation, "backend": backend.kind,
              "embedding_fingerprint": getattr(backend, "fingerprint", None),
              "documents": documents, "sources": sources,
              "count": len(chunks), "dimension": index.d,
              "files": {p.name: digest(p) for p in folder.iterdir()}}
    temporary = out / f"manifest-{generation}.tmp"
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    os.replace(temporary, out / "index_manifest.json")
    return record


def load(out_dir):
    import faiss
    record = manifest(out_dir)
    generation = record["generation"]
    if not isinstance(generation, str) or len(generation) != 32 or any(
            c not in "0123456789abcdef" for c in generation):
        raise ValueError("Invalid index generation.")
    folder = Path(out_dir) / "indexes" / generation
    for name in ("index.faiss", "meta.pkl") + (("tfidf.pkl",) if record["backend"] == "tfidf" else ()):
        if digest(folder / name) != record["files"].get(name):
            raise ValueError("Index integrity check failed. Prepare the report again.")
    with (folder / "meta.pkl").open("rb") as stream:
        chunks = pickle.load(stream)
    index = faiss.read_index(str(folder / "index.faiss"))
    if index.ntotal != len(chunks) or len(chunks) != record["count"] or index.d != record["dimension"]:
        raise ValueError("Index vectors and metadata do not match.")
    return record, folder, index, chunks
