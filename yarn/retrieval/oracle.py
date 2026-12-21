"""Compare our BM25 with bm25s (method="lucene") on the same tokens."""

from __future__ import annotations

import numpy as np

from yarn.retrieval.bm25 import BM25
from yarn.retrieval.tokenize import tokenize


def bm25s_scores(texts: list[str], query: str, k1: float, b: float, stem: bool) -> np.ndarray:
    import bm25s

    corpus_tokens = [tokenize(t, stem) for t in texts]
    r = bm25s.BM25(method="lucene", k1=k1, b=b)
    r.index(corpus_tokens, show_progress=False)
    vocab = r.vocab_dict
    q = [t for t in dict.fromkeys(tokenize(query, stem)) if t in vocab]
    if not q:
        return np.zeros(len(texts))
    return np.asarray(r.get_scores(q), dtype=np.float64)


def top_k(scores: np.ndarray, k: int) -> list[int]:
    nz = np.flatnonzero(scores)
    return [int(i) for i in nz[np.lexsort((nz, -scores[nz]))][:k]]


def compare(ours: BM25, texts: list[str], query: str, k: int = 10) -> dict:
    # bm25s "lucene" (like Lucene >= 8) drops the constant (k1 + 1) from the numerator.
    # It cannot change a ranking, so divide it out to compare scores directly.
    a = ours.scores(query) / (ours.k1 + 1)
    b = bm25s_scores(texts, query, ours.k1, ours.b, ours.stem)
    ta, tb = top_k(a, k), top_k(b, k)
    # bm25s stores scores as float32, so ties can reorder; compare with rounded scores too
    ra = top_k(np.round(a, 4), k)
    rb = top_k(np.round(b.astype(np.float64), 4), k)
    return {
        "query": query,
        "match": ta == tb or ra == rb,
        "ours": ta,
        "bm25s": tb,
        "max_abs_diff": float(np.max(np.abs(a - b))) if len(a) else 0.0,
    }
