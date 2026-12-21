"""Retrieval metrics over graded labels (0 irrelevant, 1 related, 2 answers it).

- Recall@10: share of the grade-2 chunks found in the top 10, out of min(#grade-2, 10).
- MRR: 1 / rank of the first grade-2 chunk (0 if none in the ranking).
- nDCG@10: gain 2^grade - 1, discount log2(rank + 1), normalised by the ideal ordering of all
  judged chunks for the question. Unjudged chunks count as grade 0 (and are reported as judged@10).
"""

from __future__ import annotations

import math


def recall_at(ranked: list[str], grades: dict[str, int], k: int = 10) -> float:
    rel = {c for c, g in grades.items() if g == 2}
    if not rel:
        return float("nan")
    return len(rel & set(ranked[:k])) / min(len(rel), k)


def mrr(ranked: list[str], grades: dict[str, int]) -> float:
    for i, c in enumerate(ranked, 1):
        if grades.get(c, 0) == 2:
            return 1.0 / i
    return 0.0


def dcg(gains: list[int]) -> float:
    return sum((2**g - 1) / math.log2(i + 1) for i, g in enumerate(gains, 1))


def ndcg_at(ranked: list[str], grades: dict[str, int], k: int = 10) -> float:
    ideal = dcg(sorted(grades.values(), reverse=True)[:k])
    if ideal == 0:
        return float("nan")
    return dcg([grades.get(c, 0) for c in ranked[:k]]) / ideal


def judged_at(ranked: list[str], grades: dict[str, int], k: int = 10) -> float:
    top = ranked[:k]
    return sum(c in grades for c in top) / max(len(top), 1)


def mean(xs) -> float:
    xs = [x for x in xs if not math.isnan(x)]
    return sum(xs) / len(xs) if xs else float("nan")
