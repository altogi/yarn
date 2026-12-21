"""One interface over every retriever (PROJECT_YARN.md §9).

bm25 / bm25_stem   our BM25, top k
fulltext           Neo4j's Lucene full-text index (comparison only)
dense              bge-small vectors in the Neo4j vector index
hybrid             RRF over BM25 top 50 and dense top 50
hybrid_rerank      cross-encoder over the fused top 50
graph              hybrid_rerank + graph boost (+ path evidence for "how is X connected to Y")
"""

from __future__ import annotations

from functools import lru_cache

from yarn.ingest.pipeline import ARTICLES, CHUNKS, read_jsonl
from yarn.retrieval.bm25 import BM25, INDEX_DIR, build_from_chunks

DEFAULTS = {
    "pool": 50,  # candidates per retriever, and fused candidates handed to the reranker
    "stem": False,  # BM25 tokeniser variant used inside hybrid
    "k1": 1.2,
    "b": 0.75,
    "instruction": True,  # bge query instruction
    "lam": 0.1,  # graph boost weight λ (tuned on the gold set, Phase 5)
    "hops": 1,
    "min_status": "reported",
    "as_of": None,  # ISO date: only chunks from articles published on or before it (temporal questions)
}


@lru_cache(maxsize=1)
def chunks_by_id() -> dict[str, dict]:
    return {c["id"]: c for c in read_jsonl(CHUNKS)}


@lru_cache(maxsize=1)
def articles_by_id() -> dict[str, dict]:
    return {a["id"]: a for a in read_jsonl(ARTICLES)}


def build_bm25_indexes() -> dict:
    chunks = list(chunks_by_id().values())
    out = {}
    for stem in (False, True):
        m = build_from_chunks(chunks, stem=stem)
        m.save()
        out[m.name] = {"docs": m.N, "terms": len(m.postings), "avgdl": round(m.avgdl, 1)}
    bm25_index.cache_clear()
    return out


@lru_cache(maxsize=2)
def bm25_index(stem: bool = False) -> BM25:
    name = "bm25_stem" if stem else "bm25"
    if not (INDEX_DIR / name / "meta.json").exists():
        build_bm25_indexes()
    return BM25.load(stem=stem)


def bm25_ranked(
    query: str, k: int, stem: bool = False, k1: float = 1.2, b: float = 0.75
) -> list[tuple[str, float]]:
    m = bm25_index(stem)
    m.k1, m.b = k1, b  # parameters only enter at query time, so a sweep needs no re-indexing
    try:
        return [(h.doc_id, h.score) for h in m.search(query, k)]
    finally:
        m.k1, m.b = 1.2, 0.75


def search_debug(query: str, mode: str = "hybrid", k: int = 10, **params) -> tuple[list[dict], dict]:
    """Ranked hits plus every intermediate score, for `--debug` and the UI's retrieval panel."""
    p = {**DEFAULTS, **params}
    info: dict = {"mode": mode, "params": p}
    if mode in ("bm25", "bm25_stem"):
        ranked = bm25_ranked(query, k, mode == "bm25_stem", p["k1"], p["b"])
        return [_hit(cid, s, r) for r, (cid, s) in enumerate(ranked, 1)], info
    if mode == "fulltext":
        from yarn.graph.load_corpus import fulltext_search

        return [_hit(cid, s, r) for r, (cid, s) in enumerate(fulltext_search(query, k), 1)], info
    from yarn.retrieval.dense import dense_search

    if mode == "dense":
        return [
            _hit(cid, s, r) for r, (cid, s) in enumerate(dense_search(query, k, p["instruction"]), 1)
        ], info

    from yarn.retrieval.fuse import rrf

    if p["as_of"]:  # filter inside each retriever, before fusion, so later articles can't crowd the pool
        ok = _published_by(p["as_of"])
        wide = 6 * p["pool"]
        lex = [x for x in bm25_ranked(query, wide, p["stem"], p["k1"], p["b"]) if ok(x[0])][: p["pool"]]
        sem = [x for x in dense_search(query, wide, p["instruction"]) if ok(x[0])][: p["pool"]]
    else:
        lex = bm25_ranked(query, p["pool"], p["stem"], p["k1"], p["b"])
        sem = dense_search(query, p["pool"], p["instruction"])
    fused = rrf([c for c, _ in lex], [c for c, _ in sem])
    blank = {"bm25_rank": None, "bm25_score": None, "dense_rank": None, "dense_score": None, "rrf": None}
    comp = {cid: dict(blank) for cid, _ in fused}
    for r, (cid, sc) in enumerate(lex, 1):
        comp[cid].update(bm25_rank=r, bm25_score=round(sc, 3))
    for r, (cid, sc) in enumerate(sem, 1):
        comp[cid].update(dense_rank=r, dense_score=round(sc, 4))
    for cid, s in fused:
        comp[cid]["rrf"] = round(s, 5)
    if mode == "hybrid":
        return [_hit(cid, s, r, comp[cid]) for r, (cid, s) in enumerate(fused[:k], 1)], info

    from yarn.retrieval.rerank import rerank_scores, sigmoid

    cand = [cid for cid, _ in fused[: p["pool"]]]
    ctx = None
    if mode == "graph":
        from yarn.retrieval.graph_expand import expand

        ctx = expand(query, hops=p["hops"], min_status=p["min_status"])
        cand += [
            c for c in ctx.path_chunks if c not in cand and (not p["as_of"] or _published_by(p["as_of"])(c))
        ]
        info.update(linked=ctx.linked, paths=ctx.paths, subgraph_entities=len(ctx.entities))
    elif mode != "hybrid_rerank":
        raise ValueError(f"unknown mode {mode!r}")
    logits = rerank_scores(query, [chunks_by_id()[c]["text"] for c in cand])
    scored = []
    for cid, z in zip(cand, logits, strict=True):
        c = comp.setdefault(cid, dict(blank))
        c["rerank"] = round(z, 3)
        final = z
        if ctx is not None:
            c["boost"] = ctx.boost.get(cid, 0.0)
            final = sigmoid(z) + p["lam"] * c["boost"]
        scored.append((cid, final))
    scored.sort(key=lambda x: -x[1])
    return [_hit(cid, s, r, comp[cid]) for r, (cid, s) in enumerate(scored[:k], 1)], info


def _published_by(as_of: str):
    def ok(cid: str) -> bool:
        d = articles_by_id().get(chunks_by_id()[cid]["article_id"], {}).get("published_at")
        return bool(d) and d[:10] <= as_of

    return ok


def search(query: str, mode: str = "hybrid", k: int = 10, **params) -> list[dict]:
    return search_debug(query, mode, k, **params)[0]


def _hit(cid: str, score: float, rank: int, components: dict | None = None) -> dict:
    c = chunks_by_id()[cid]
    a = articles_by_id().get(c["article_id"], {})
    return {
        "chunk_id": cid,
        "score": float(score),
        "rank": rank,
        "components": components or {},
        "article_id": c["article_id"],
        "outlet": a.get("outlet"),
        "published_at": a.get("published_at"),
        "title": a.get("title"),
        "text": c["text"],
    }
