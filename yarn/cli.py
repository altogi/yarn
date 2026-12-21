"""The `pin` command line. Each subcommand imports its module lazily so `pin --help` is fast."""

from __future__ import annotations

import argparse
import sys

MODES = ["bm25", "bm25_stem", "fulltext", "dense", "hybrid", "hybrid_rerank", "graph"]


def _not_yet(name: str):
    def run(_args):
        print(f"`pin {name}` is not built yet (see PROGRESS.md).", file=sys.stderr)
        return 2

    return run


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pin", description="Project Yarn: the news story as a graph.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("ingest", help="Fetch, clean, dedupe and chunk the seed sources")
    s.add_argument("--discover", action="store_true", help="Also query GDELT for more articles")
    s.add_argument(
        "--refine-dates", action="store_true", help="Only refine month-only dates in stored articles"
    )
    s.set_defaults(func=_ingest)

    s = sub.add_parser("extract", help="LLM extraction with verification (cached by chunk hash)")
    s.add_argument("--limit", type=int, default=None)
    s.add_argument("--workers", type=int, default=8)
    s.set_defaults(func=_extract)

    sub.add_parser("resolve", help="Entity resolution").set_defaults(func=_resolve)
    sub.add_parser("load", help="Write to Neo4j and rebuild YARN edges").set_defaults(func=_load)
    sub.add_parser("communities", help="Leiden communities + cited summaries (Phase 10)").set_defaults(
        func=_communities
    )

    s = sub.add_parser("search", help="Search chunks")
    s.add_argument("q")
    s.add_argument("--mode", choices=MODES, default="hybrid")
    s.add_argument("-k", type=int, default=10)
    s.add_argument("--debug", action="store_true")
    s.set_defaults(func=_search)

    s = sub.add_parser("ask", help="Graph-aware answer with citations")
    s.add_argument("q")
    s.set_defaults(func=_not_yet("ask"))

    s = sub.add_parser("investigate", help="Run the investigation agent")
    s.add_argument("task")
    s.set_defaults(func=_not_yet("investigate"))

    s = sub.add_parser("label", help="Review or edit gold-set relevance labels")
    s.add_argument("qid", nargs="?", help="question id; omit to print a random spot-check sample")
    s.add_argument("chunk_id", nargs="?")
    s.add_argument("grade", nargs="?", type=int, choices=[0, 1, 2], help="set a human label")
    s.add_argument("--sample", type=int, default=10)
    s.set_defaults(func=_label)

    s = sub.add_parser("eval", help="Print the metrics table")
    s.add_argument("--retrieval-only", action="store_true")
    s.add_argument("--configs", nargs="*", default=None)
    s.add_argument("--no-judge", action="store_true", help="score with existing labels only")
    s.add_argument("--no-sweeps", action="store_true")
    s.add_argument("--judge-sweeps", action="store_true", help="also judge unjudged top-10s of sweep runs")
    s.set_defaults(func=_eval)

    sub.add_parser("health", help="Check Neo4j and settings").set_defaults(func=_health)
    return p


def _ingest(args) -> int:
    from yarn.ingest.pipeline import ingest, refine_stored_dates

    if args.refine_dates:
        print(f"refined {refine_stored_dates()} dates")
        return 0
    stats = ingest(discover=args.discover)
    for k, v in stats.items():
        print(f"{k:>20}: {dict(v) if hasattr(v, 'items') else v}")
    return 0


def _extract(args) -> int:
    from yarn.extract.run import extract
    from yarn.llm import usage_summary

    stats = extract(limit=args.limit, workers=args.workers)
    if not args.limit:
        from yarn.extract.summarize import summarise

        stats["summaries"] = summarise(workers=args.workers)
    for k, v in stats.items():
        print(f"{k:>20}: {dict(v) if hasattr(v, 'items') else v}")
    print("usage (all phase3 calls so far):", usage_summary("phase3"))
    return 0


def _resolve(_args) -> int:
    from yarn.resolve.resolve import resolve

    for k, v in resolve().items():
        print(f"{k:>10}: {dict(v) if hasattr(v, 'items') else v}")
    return 0


def _communities(_args) -> int:
    from yarn.graph.communities import build

    print(build())
    return 0


def _load(_args) -> int:
    from yarn.graph.load_corpus import load_corpus
    from yarn.ingest.pipeline import ARTICLES, CHUNKS, read_jsonl
    from yarn.retrieval.search import build_bm25_indexes

    chunks = read_jsonl(CHUNKS)
    print("neo4j:", load_corpus(read_jsonl(ARTICLES), chunks))
    from yarn.retrieval.dense import load_embeddings

    print("vectors:", load_embeddings(chunks))
    for name, info in build_bm25_indexes().items():
        print(f"{name}: {info}")
    from yarn.resolve.resolve import ENTITIES

    if ENTITIES.exists():
        from yarn.graph.claims import load_graph

        print("graph:", load_graph())
    else:
        print("graph: skipped (run `pin extract` and `pin resolve` first)")
    return 0


def _search(args) -> int:
    import json
    import textwrap

    from yarn.retrieval.search import search_debug

    hits, info = search_debug(args.q, mode=args.mode, k=args.k)
    if args.debug:
        extra = {k: v for k, v in info.items() if k in ("linked", "subgraph_entities")}
        print("debug:", json.dumps(extra, ensure_ascii=False))
        for p in info.get("paths", []):
            print(
                "  path:",
                " | ".join(f"{h['from']} -{h['predicate']}-> {h['to']} ({h['status']})" for h in p["hops"]),
            )
    if not hits:
        print("no results")
    for h in hits:
        snippet = textwrap.shorten(h["text"], 150, placeholder=" ...")
        print(f"{h['rank']:>2}. {h['score']:7.3f}  {h['chunk_id']}  {h['outlet']}, {h['published_at']}")
        if args.debug and h["components"]:
            print("      " + "  ".join(f"{k}={v}" for k, v in h["components"].items()))
        print(f"      {snippet}")
    return 0


def _eval(args) -> int:
    from yarn.evaluation.run import run_eval, table

    out = run_eval(
        args.configs,
        judge=not args.no_judge,
        do_sweeps=not args.no_sweeps,
        judge_sweeps=args.judge_sweeps,
        retrieval_only=args.retrieval_only,
    )
    print(f"\nRetrieval on {out['n_questions']} answerable gold questions ({out['n_labels']} labels)\n")
    print(table(out))
    if "other" in out:
        print("\nOther metrics:", out["other"])
    print("\nwritten:", out["path"])
    return 0


def _label(args) -> int:
    import json
    import random
    import textwrap
    from datetime import UTC, datetime

    from yarn.evaluation.judge import HUMAN, load_gold, load_labels
    from yarn.retrieval.search import chunks_by_id

    gold = {q["id"]: q for q in load_gold()}
    labels = load_labels()
    if args.grade is not None:
        row = {
            "qid": args.qid,
            "chunk_id": args.chunk_id,
            "grade": args.grade,
            "rationale": "human override",
            "judged_by": "human",
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        with HUMAN.open("a") as f:
            f.write(json.dumps(row) + "\n")
        print("saved:", row)
        return 0
    if args.qid:
        rows = sorted((r for (q, _), r in labels.items() if q == args.qid), key=lambda r: -r["grade"])
    else:
        rows = random.Random(5).sample(
            sorted(labels.values(), key=lambda r: (r["qid"], r["chunk_id"])), args.sample
        )
    for r in rows:
        q = gold[r["qid"]]
        text = textwrap.shorten(chunks_by_id()[r["chunk_id"]]["text"], 300, placeholder=" ...")
        print(f"[{r['qid']}] {q['question']}\n  grade {r['grade']} ({r['judged_by']}): {r['rationale']}")
        print(f"  {r['chunk_id']}: {text}\n")
    print("override with: pin label <qid> <chunk_id> <0|1|2>")
    return 0


def _health(_args) -> int:
    from yarn.config import settings
    from yarn.graph.db import ping

    ok = ping()
    print(f"neo4j: {'ok' if ok else 'DOWN'} ({settings.neo4j_uri})")
    print(f"anthropic key: {'set' if settings.has_anthropic_key else 'MISSING'}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args) or 0


if __name__ == "__main__":
    raise SystemExit(main())
