"""Fold syndicated copies: same day ±2 and Jaccard similarity of 5-word shingles ≥ 0.6."""

from __future__ import annotations

import re
from datetime import date


def shingles(text: str, k: int = 5) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i : i + k]) for i in range(max(len(words) - k + 1, 0))}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _day(s: str | None) -> date | None:
    if not s or len(s) < 10:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def fold_syndicated(articles: list[dict], threshold: float = 0.6, days: int = 2) -> list[dict]:
    """Set `syndicated_from` on copies. `articles` need id, text, published_at.

    Earliest (then first-seen) wins. Each copy points at an original, never at another copy.
    Returns a list of {copy, original, jaccard} decisions for the log.
    """
    order = sorted(range(len(articles)), key=lambda i: (articles[i].get("published_at") or "9999", i))
    sh = {a["id"]: shingles(a["text"]) for a in articles}
    originals: list[dict] = []
    decisions = []
    for i in order:
        a = articles[i]
        a["syndicated_from"] = None
        da = _day(a.get("published_at"))
        best, best_j = None, 0.0
        for o in originals:
            do = _day(o.get("published_at"))
            if da and do and abs((da - do).days) > days:
                continue
            j = jaccard(sh[a["id"]], sh[o["id"]])
            if j > best_j:
                best, best_j = o, j
        if best is not None and best_j >= threshold:
            a["syndicated_from"] = best["id"]
            decisions.append({"copy": a["id"], "original": best["id"], "jaccard": round(best_j, 3)})
        else:
            originals.append(a)
    return decisions
