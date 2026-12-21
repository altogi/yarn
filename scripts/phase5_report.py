"""Phase 5 extras for Chapter 5: paired bootstrap between configs, RRF vs weighted fusion, judge cost."""

import json
import random
import sys
from functools import partial
from pathlib import Path

from yarn.evaluation.judge import load_gold, load_labels
from yarn.evaluation.metrics import mean, ndcg_at
from yarn.evaluation.run import answerable, grades_by_q
from yarn.llm import usage_summary
from yarn.retrieval.dense import dense_search
from yarn.retrieval.fuse import rrf, weighted
from yarn.retrieval.search import bm25_ranked

res = json.loads(Path(sys.argv[1]).read_text())
cfg = res["configs"]


def boot(a: str, b: str, n: int = 10000) -> dict:
    qs = list(cfg[a]["per_question"])
    d = [cfg[b]["per_question"][q]["ndcg@10"] - cfg[a]["per_question"][q]["ndcg@10"] for q in qs]
    rng = random.Random(0)
    means = sorted(sum(rng.choice(d) for _ in d) / len(d) for _ in range(n))
    return {
        "delta": round(sum(d) / len(d), 3),
        "ci95": [round(means[int(0.025 * n)], 3), round(means[int(0.975 * n)], 3)],
        "wins/ties/losses": [
            sum(x > 1e-9 for x in d),
            sum(abs(x) <= 1e-9 for x in d),
            sum(x < -1e-9 for x in d),
        ],
    }


out = {
    "bootstrap": {
        f"{a} -> {b}": boot(a, b)
        for a, b in [
            ("bm25", "dense"),
            ("bm25", "hybrid"),
            ("hybrid", "hybrid_rerank"),
            ("hybrid_rerank", "graph"),
            ("bm25", "graph"),
        ]
    }
}

gold, labels = load_gold(), load_labels()
g = grades_by_q(labels)
fusion = {}


def weighted_raw(lex, sem):  # no normalisation: BM25's scale decides everything
    s = {}
    for c, v in [*lex, *sem]:
        s[c] = s.get(c, 0) + 0.5 * v
    return sorted(s.items(), key=lambda x: -x[1])


fusers = {"rrf": lambda lex, sem: rrf([c for c, _ in lex], [c for c, _ in sem])}
for a in (0.3, 0.5, 0.7):
    fusers[f"weighted a={a}"] = partial(lambda lex, sem, a: weighted([lex, sem], [a, 1 - a]), a=a)
fusers["weighted raw a=0.5"] = weighted_raw
for name, fn in fusers.items():
    vals, judged = [], []
    for q in answerable(gold):
        lex, sem = bm25_ranked(q["question"], 50), dense_search(q["question"], 50, True)
        top = [c for c, _ in fn(lex, sem)[:10]]
        vals.append(ndcg_at(top, g[q["id"]]))
        judged.append(sum(c in g[q["id"]] for c in top) / 10)
    fusion[name] = {"ndcg@10": round(mean(vals), 3), "judged@10": round(mean(judged), 2)}
out["fusion"] = fusion
q = answerable(gold)[0]["question"]
out["score_scales_example"] = {
    "query": q,
    "bm25_top3": [round(s, 2) for _, s in bm25_ranked(q, 3)],
    "dense_top3": [round(s, 3) for _, s in dense_search(q, 50, True)[:3]],
}
out["usage_phase5"] = usage_summary("phase5")
print(json.dumps(out, indent=1))
Path("data/processed/phase5_report.json").write_text(json.dumps(out, indent=1))
