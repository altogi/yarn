"""Cross-encoder reranking: read (query, passage) together and score relevance directly."""

from __future__ import annotations

import math
from functools import lru_cache

from yarn.config import settings


@lru_cache(maxsize=1)
def model():
    import torch
    from sentence_transformers import CrossEncoder

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    return CrossEncoder(settings.rerank_model, device=device, max_length=512)


def rerank_scores(query: str, texts: list[str]) -> list[float]:
    """Raw logits (higher = more relevant). Use sigmoid() for a 0..1 score."""
    if not texts:
        return []
    todo = [t for t in texts if (query, t) not in _CACHE]
    if todo:
        for t, z in zip(todo, _predict(query, todo), strict=True):
            _CACHE[(query, t)] = z
    return [_CACHE[(query, t)] for t in texts]


_CACHE: dict[tuple[str, str], float] = {}  # (query, passage) -> logit; scores are deterministic


def _predict(query: str, texts: list[str]) -> list[float]:
    # activation_fn=Identity keeps logits; bge-reranker outputs one logit per pair
    import torch

    return [float(x) for x in model().predict([(query, t) for t in texts], activation_fn=torch.nn.Identity())]


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))
