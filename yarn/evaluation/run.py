"""`pin eval`: pool, judge, score and sweep the retrievers on the gold set (PROJECT_YARN.md §12)."""

from __future__ import annotations

import json
import statistics
import time
from collections import defaultdict
from datetime import datetime

from yarn.config import PROCESSED, ROOT
from yarn.evaluation.judge import judge as judge_chunks
from yarn.evaluation.judge import load_gold, load_labels
from yarn.evaluation.metrics import judged_at, mean, mrr, ndcg_at, recall_at
from yarn.retrieval.search import chunks_by_id, search

RESULTS = ROOT / "eval" / "results"
CONFIGS = {
    "bm25": ("bm25", {}),
    "dense": ("dense", {}),
    "hybrid": ("hybrid", {}),
    "hybrid_rerank": ("hybrid_rerank", {}),
    "graph": ("graph", {}),
}
POOL_EXTRA = {"bm25_stem": ("bm25_stem", {})}
POOL_DEPTH = 20


def answerable(gold: list[dict]) -> list[dict]:
    return [q for q in gold if q["type"] != "unanswerable"]


def ranking(q: dict, mode: str, params: dict, k: int = 10) -> list[str]:
    return [h["chunk_id"] for h in search(q["question"], mode=mode, k=k, **params)]


def pool_and_judge(gold: list[dict], runs: dict, depth: int = POOL_DEPTH, workers: int = 4) -> dict:
    """Judge every unjudged chunk in the top `depth` of every run. Returns counts."""
    from concurrent.futures import ThreadPoolExecutor

    labels = load_labels()
    texts = {cid: c["text"] for cid, c in chunks_by_id().items()}
    stats = {"pooled": 0, "newly_judged": 0}
    jobs = []
    for q in answerable(gold):  # rank first (local models), then judge in parallel (API calls)
        pool: list[str] = []
        for mode, params in runs.values():
            for cid in ranking(q, mode, params, depth):
                if cid not in pool:
                    pool.append(cid)
        stats["pooled"] += len(pool)
        todo = [c for c in pool if (q["id"], c) not in labels]
        if todo:
            jobs.append((q, todo))
    with ThreadPoolExecutor(workers) as ex:
        for q, rows in zip(
            [q for q, _ in jobs], ex.map(lambda j: judge_chunks(j[0], j[1], texts), jobs), strict=True
        ):
            stats["newly_judged"] += len(rows)
            print(f"  {q['id']}: judged {len(rows)}", flush=True)
    return stats


def grades_by_q(labels: dict) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for (qid, cid), r in labels.items():
        out[qid][cid] = r["grade"]
    return out


def score(gold: list[dict], runs: dict, labels: dict) -> dict:
    g = grades_by_q(labels)
    out = {}
    for name, (mode, params) in runs.items():
        per_q = {}
        for q in answerable(gold):
            r = ranking(q, mode, params)
            gq = g.get(q["id"], {})
            per_q[q["id"]] = {
                "type": q["type"],
                "recall@10": recall_at(r, gq),
                "mrr": mrr(r, gq),
                "ndcg@10": ndcg_at(r, gq),
                "judged@10": judged_at(r, gq),
                "top10": r,
            }
        out[name] = {
            "params": params,
            "recall@10": mean(v["recall@10"] for v in per_q.values()),
            "mrr": mean(v["mrr"] for v in per_q.values()),
            "ndcg@10": mean(v["ndcg@10"] for v in per_q.values()),
            "judged@10": mean(v["judged@10"] for v in per_q.values()),
            "by_type": {
                t: mean(v["ndcg@10"] for v in per_q.values() if v["type"] == t)
                for t in sorted({v["type"] for v in per_q.values()})
            },
            "per_question": per_q,
        }
    return out


def latency(gold: list[dict], runs: dict) -> dict[str, float]:
    """p50 wall-clock ms per query with every cache cleared (models stay loaded)."""
    from yarn.retrieval import dense, graph_expand, rerank

    search("warm up the models", mode="graph")
    out = {}
    for name, (mode, params) in runs.items():
        times = []
        for q in answerable(gold):
            dense.dense_search.cache_clear()
            graph_expand.expand.cache_clear()
            rerank._CACHE.clear()
            t = time.perf_counter()
            search(q["question"], mode=mode, k=10, **params)
            times.append((time.perf_counter() - t) * 1000)
        out[name] = statistics.median(times)
    return out


def sweeps(gold: list[dict], labels: dict) -> dict:
    """Parameter studies for Chapter 5. Unjudged chunks count as 0; judged@10 shows how far to trust it."""
    res: dict = {}

    def nd(runs):
        s = score(gold, runs, labels)
        keep = ("ndcg@10", "mrr", "judged@10")
        return {k: {m: v[m] for m in keep} for k, v in s.items()}

    grid = [(k1, b) for k1 in (0.5, 0.9, 1.2, 1.5, 2.0) for b in (0.25, 0.5, 0.75, 1.0)]
    res["bm25_k1_b"] = nd({f"k1={k1},b={b}": ("bm25", {"k1": k1, "b": b}) for k1, b in grid})
    res["bm25_stemming"] = nd({"bm25": ("bm25", {}), "bm25_stem": ("bm25_stem", {})})
    res["dense_instruction"] = nd(
        {"with": ("dense", {"instruction": True}), "without": ("dense", {"instruction": False})}
    )
    lams = (0.0, 0.1, 0.2, 0.3, 0.5, 1.0)
    res["graph_lambda_hops"] = nd(
        {f"lam={lam},hops={h}": ("graph", {"lam": lam, "hops": h}) for h in (1, 2) for lam in lams}
    )
    return res


def other_metrics() -> dict:
    """Non-retrieval rows of §12.3 that exist so far."""
    out = {}
    board = PROCESSED / "phase4_board.json"
    if board.exists():
        b = json.loads(board.read_text())
        out["extraction_board_recall"] = b["checks"]["board_recall_exact_status"]
    rej = PROCESSED / "rejected_claims.jsonl"
    if rej.exists():
        from collections import Counter

        rows = [json.loads(x) for x in rej.read_text().splitlines() if x.strip()]
        out["rejected_by_reason"] = dict(Counter(r["reason"].split(":")[0] for r in rows))
    out["entity_resolution"] = resolution_pairs()
    return out


def resolution_pairs() -> dict:
    """Alias pairs from aliases.yaml (merged?) and never_merge_with traps (kept apart?), where both occur."""
    import yaml

    from yarn.config import FIXTURES
    from yarn.ingest.pipeline import read_jsonl
    from yarn.resolve.names import normalise
    from yarn.resolve.resolve import ENTITIES

    ents = read_jsonl(ENTITIES)
    where: dict[str, set[str]] = defaultdict(set)
    for e in ents:
        for n in [e["canonical_name"], *e["aliases"]]:
            where[normalise(n, e["type"])].add(e["id"])
    pos_ok = pos_n = neg_ok = neg_n = 0
    recs = yaml.safe_load((FIXTURES / "aliases.yaml").read_text())
    for rec in recs:
        canon = where.get(normalise(rec["canonical"], rec["type"]), set())
        for a in rec.get("aliases") or []:
            ids = where.get(normalise(a, rec["type"]))
            if canon and ids:
                pos_n += 1
                pos_ok += ids == canon
        for other in rec.get("never_merge_with") or []:
            o = where.get(normalise(other, rec["type"]), set())
            if canon and o:
                neg_n += 1
                neg_ok += not (canon & o)
    return {"alias_pairs_merged": f"{pos_ok}/{pos_n}", "never_merge_kept_apart": f"{neg_ok}/{neg_n}"}


def sweep_runs() -> dict:
    runs = {
        f"bm25 k1={k1},b={b}": ("bm25", {"k1": k1, "b": b})
        for k1 in (0.5, 0.9, 1.2, 1.5, 2.0)
        for b in (0.25, 0.5, 0.75, 1.0)
    }
    runs["dense no-instruction"] = ("dense", {"instruction": False})
    runs.update(
        {
            f"graph lam={lam},hops={h}": ("graph", {"lam": lam, "hops": h})
            for h in (1, 2)
            for lam in (0.0, 0.1, 0.2, 0.3, 0.5, 1.0)
        }
    )
    return runs


def run_eval(
    config_names: list[str] | None = None,
    judge: bool = True,
    do_sweeps: bool = True,
    judge_sweeps: bool = False,
    retrieval_only: bool = False,
) -> dict:
    gold = load_gold()
    runs = {k: v for k, v in CONFIGS.items() if not config_names or k in config_names}
    out: dict = {"ts": datetime.now().isoformat(timespec="seconds"), "n_questions": len(answerable(gold))}
    if judge:
        out["pool"] = pool_and_judge(gold, {**runs, **POOL_EXTRA})
        if judge_sweeps:
            out["pool_sweeps"] = pool_and_judge(gold, sweep_runs(), depth=10)
    labels = load_labels()
    out["n_labels"] = len(labels)
    out["configs"] = score(gold, runs, labels)
    for name, ms in latency(gold, runs).items():
        out["configs"][name]["p50_ms"] = ms
    if do_sweeps:
        out["sweeps"] = sweeps(gold, labels)
    if not retrieval_only:
        out["other"] = other_metrics()
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{out['ts'].replace(':', '')}.json"
    path.write_text(json.dumps(out, indent=1, default=str))
    out["path"] = str(path.relative_to(ROOT))
    return out


def table(out: dict) -> str:
    lines = [
        f"{'config':<15} {'Recall@10':>9} {'MRR':>6} {'nDCG@10':>8} {'judged@10':>9} {'p50 ms':>7}",
    ]
    for name, m in out["configs"].items():
        lines.append(
            f"{name:<15} {m['recall@10']:>9.3f} {m['mrr']:>6.3f} {m['ndcg@10']:>8.3f} "
            f"{m['judged@10']:>9.2f} {m.get('p50_ms', float('nan')):>7.1f}"
        )
    return "\n".join(lines)
