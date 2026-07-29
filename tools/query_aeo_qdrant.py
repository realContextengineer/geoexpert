#!/usr/bin/env python3
"""Read-only retrieval from the isolated AEO Expert evidence collection."""

from __future__ import annotations

import argparse
import json
from typing import Any

from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer


COLLECTION = "aeo_expert_evidence"
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


def retrieve(query: str, limit: int = 6) -> list[dict[str, Any]]:
    query = query.strip()
    if not query:
        raise ValueError("An evidence query is required.")
    if len(query) > 2000:
        raise ValueError("Evidence query is too long.")

    client = QdrantClient(url="http://127.0.0.1:6333", timeout=10)
    model = SentenceTransformer(MODEL_NAME)
    vector = model.encode(query, normalize_embeddings=True).tolist()
    base_conditions = [
        models.FieldCondition(key="project_id", match=models.MatchValue(value="aeoexpert")),
        models.FieldCondition(key="verification_status", match=models.MatchValue(value="verified")),
    ]
    primary = client.query_points(
        collection_name=COLLECTION,
        query=vector,
        query_filter=models.Filter(
            must=[
                *base_conditions,
                models.FieldCondition(key="authority_level", match=models.MatchValue(value="primary")),
            ]
        ),
        limit=min(3, limit),
        with_payload=True,
        with_vectors=False,
    )
    general = client.query_points(
        collection_name=COLLECTION,
        query=vector,
        query_filter=models.Filter(must=base_conditions),
        limit=max(1, min(limit, 12)),
        with_payload=True,
        with_vectors=False,
    )
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for point in [*primary.points, *general.points]:
        payload = point.payload or {}
        chunk_id = str(payload.get("chunk_id") or "")
        if not chunk_id or chunk_id in seen:
            continue
        seen.add(chunk_id)
        rows.append(
            {
                "score": round(float(point.score), 4),
                "title": payload.get("title"),
                "source_type": payload.get("source_type"),
                "authority_level": payload.get("authority_level"),
                "page_number": payload.get("page_number"),
                "chunk_id": payload.get("chunk_id"),
                "source_ref": f"qdrant://{COLLECTION}/{payload.get('chunk_id')}",
                "text": payload.get("text"),
            }
        )
        if len(rows) >= limit:
            break
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args()
    print(json.dumps({"query": args.query, "results": retrieve(args.query, args.limit)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
