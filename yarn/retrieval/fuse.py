"""Reciprocal Rank Fusion: score(d) = sum over lists of 1 / (k + rank(d)), ranks starting at 1."""

from __future__ import annotations

RRF_K = 60


def rrf(*ranked_lists: list[str], k: int = RRF_K) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    for lst in ranked_lists:
        for rank, doc in enumerate(lst, start=1):
            scores[doc] = scores.get(doc, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: -x[1])


def weighted(score_lists: list[list[tuple[str, float]]], weights: list[float]) -> list[tuple[str, float]]:
    """Weighted score fusion after per-list min-max normalisation (shown for comparison only)."""
    out: dict[str, float] = {}
    for lst, w in zip(score_lists, weights, strict=True):
        if not lst:
            continue
        vals = [s for _, s in lst]
        lo, hi = min(vals), max(vals)
        for doc, s in lst:
            out[doc] = out.get(doc, 0.0) + w * ((s - lo) / (hi - lo) if hi > lo else 1.0)
    return sorted(out.items(), key=lambda x: -x[1])
