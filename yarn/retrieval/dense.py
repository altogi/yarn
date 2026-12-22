"""Dense retrieval: bge-small embeddings stored on Chunk nodes, searched with Neo4j's vector index.

Embeddings are cached on disk keyed by a hash of the chunk text, so `pin load` only embeds new chunks.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache

import numpy as np

from yarn.config import CACHE, settings

# bge v1.5 models are trained with this instruction on the *query* side only (passages get none).
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "
EMB_DIR = CACHE / "embeddings"
STALE_MARGIN = 20  # extra hits fetched so that skipping stale chunks still leaves k


def _slug(model: str) -> str:
    return model.replace("/", "__")


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


@lru_cache(maxsize=1)
def model():
    import torch
    from sentence_transformers import SentenceTransformer

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    return SentenceTransformer(settings.embed_model, device=device)


def embed_passages(texts: list[str]) -> np.ndarray:
    return model().encode(texts, batch_size=32, normalize_embeddings=True, convert_to_numpy=True)


def embed_query(query: str, instruction: bool = True) -> np.ndarray:
    q = (BGE_QUERY_INSTRUCTION + query) if instruction else query
    return model().encode([q], normalize_embeddings=True, convert_to_numpy=True)[0]


def chunk_embeddings(chunks: list[dict]) -> dict[str, np.ndarray]:
    """chunk id -> unit vector, from the disk cache where possible."""
    d = EMB_DIR / _slug(settings.embed_model)
    d.mkdir(parents=True, exist_ok=True)
    index_path = d / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    vecs = np.load(d / "vectors.npy") if (d / "vectors.npy").exists() else np.zeros((0, 384), np.float32)
    todo = [c for c in chunks if text_hash(c["text"]) not in index]
    if todo:
        new = embed_passages([c["text"] for c in todo]).astype(np.float32)
        for i, c in enumerate(todo):
            index[text_hash(c["text"])] = len(vecs) + i
        vecs = np.vstack([vecs, new])
        np.save(d / "vectors.npy", vecs)
        index_path.write_text(json.dumps(index))
    return {c["id"]: vecs[index[text_hash(c["text"])]] for c in chunks}


def load_embeddings(chunks: list[dict], batch: int = 200) -> dict:
    """Write each chunk's vector to Neo4j (the vector index picks it up)."""
    from yarn.graph.db import driver

    emb = chunk_embeddings(chunks)
    rows = [{"id": cid, "v": v.tolist()} for cid, v in emb.items()]
    with driver().session() as s:
        for i in range(0, len(rows), batch):
            s.run(
                "UNWIND $rows AS r MATCH (c:Chunk {id: r.id}) "
                "CALL db.create.setNodeVectorProperty(c, 'embedding', r.v)",
                rows=rows[i : i + batch],
            )
        s.run("CALL db.awaitIndexes(120)")
    return {"embedded": len(rows), "model": settings.embed_model}


@lru_cache(maxsize=4096)
def dense_search(query: str, k: int = 50, instruction: bool = True) -> list[tuple[str, float]]:
    """Top-k chunks by cosine similarity, via the `chunk_embedding` vector index."""
    from yarn.graph.db import driver

    v = embed_query(query, instruction).tolist()
    with driver().session() as s:
        res = s.run(
            "CALL db.index.vector.queryNodes('chunk_embedding', $k, $v) YIELD node, score "
            "RETURN node.id AS id, score",
            k=k + STALE_MARGIN,
            v=v,
        )
        # `pin load` merges and never deletes, so chunks of articles dropped by a later ingest can
        # linger in Neo4j. The corpus on disk is the truth: skip anything it does not contain.
        from yarn.retrieval.search import chunks_by_id

        known = chunks_by_id()
        return [(r["id"], r["score"]) for r in res if r["id"] in known][:k]
