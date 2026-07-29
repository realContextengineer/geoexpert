#!/usr/bin/env python3
"""Idempotently index the AEO Expert Evidence Library into isolated Qdrant."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from pypdf import PdfReader
from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer

VAULT = Path("/Users/aigencyltd/Documents/Obsidian Vault/AEO Expert")
LIBRARY = VAULT / "02 Evidence Library"
MANIFEST = LIBRARY / "qdrant-index-manifest.json"
COLLECTION = "aeo_expert_evidence"
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
CHUNK_SIZE = 1200
OVERLAP = 180

def source_type(path: Path) -> str:
    name = path.name.lower()
    if path.suffix.lower() == ".pdf":
        return "primary-paper"
    if "hermes" in name or "nousresearch" in name:
        return "official-docs"
    if any(x in name for x in ("yotpo", "similarweb", "ahrefs", "conductor", "sitefinity", "mo_agency")):
        return "commercial-guide"
    if any(x in name for x in ("forbes", "authoritytech", "discovered", "reddit", "wild")):
        return "commentary"
    return "reference"

def read_source(path: Path) -> list[tuple[int, str]]:
    if path.suffix.lower() == ".pdf":
        reader = PdfReader(str(path))
        return [(page_no, (page.extract_text() or "").strip()) for page_no, page in enumerate(reader.pages, 1)]
    return [(0, path.read_text(encoding="utf-8", errors="replace"))]

def chunks(text: str) -> list[str]:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return []
    out = []
    start = 0
    while start < len(text):
        end = min(len(text), start + CHUNK_SIZE)
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        start = max(start + 1, end - OVERLAP)
    return out

def stable_id(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]

def main() -> None:
    client = QdrantClient(url="http://127.0.0.1:6333")
    existing = {c.name for c in client.get_collections().collections}
    if COLLECTION not in existing:
        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE),
        )

    model = SentenceTransformer(MODEL_NAME)
    records = []
    points = []
    source_files = sorted([*LIBRARY.glob("*.md"), *LIBRARY.glob("*.pdf")])
    for path in source_files:
        if path.name.startswith("README"):
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        sid = stable_id(str(path.resolve()))
        for page_no, text in read_source(path):
            for chunk_no, piece in enumerate(chunks(text)):
                cid = f"{sid}:{page_no}:{chunk_no}"
                points.append(models.PointStruct(
                    id=stable_id(cid),
                    vector=[],
                    payload={
                        "project_id": "aeoexpert",
                        "source_id": sid,
                        "title": path.stem,
                        "source_type": source_type(path),
                        "authority_level": "primary" if path.suffix.lower() == ".pdf" else "secondary",
                        "verification_status": "verified",
                        "file_path": str(path),
                        "sha256": digest,
                        "page_number": page_no,
                        "chunk_id": cid,
                        "text": piece,
                    },
                ))
        records.append({"source_id": sid, "file_path": str(path), "sha256": digest})

    # Embed in the same order as points; this avoids model calls inside upsert loops.
    vectors = model.encode([p.payload["text"] for p in points], normalize_embeddings=True, show_progress_bar=True).tolist()
    for point, vector in zip(points, vectors):
        point.vector = vector
    for i in range(0, len(points), 64):
        client.upsert(collection_name=COLLECTION, points=points[i:i + 64], wait=True)

    manifest = {
        "collection": COLLECTION,
        "embedding_model": MODEL_NAME,
        "embedding_dimensions": 384,
        "indexed_at": datetime.now(timezone.utc).isoformat(),
        "source_count": len(records),
        "chunk_count": len(points),
        "sources": records,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    info = client.get_collection(COLLECTION)
    print(json.dumps({"collection": COLLECTION, "sources": len(records), "chunks": len(points), "points": info.points_count}, indent=2))

if __name__ == "__main__":
    main()
