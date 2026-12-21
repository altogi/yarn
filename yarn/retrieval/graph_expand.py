"""The graph-aware step (PROJECT_YARN.md §9.5).

1. Link entities named in the query (alias table, then rapidfuzz).
2. Pull their YARN neighbourhood (1 or 2 hops), keeping only edges at or above a minimum status.
3. graph_boost(chunk) = 1.0 if the chunk is evidence for a claim inside that subgraph,
                        0.5 if it only mentions an entity in the subgraph, else 0.
4. For "how is X connected to Y" questions, run the shortest-path query and add the evidence
   chunks of every hop to the candidate pool.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

import yaml
from rapidfuzz import fuzz

from yarn.config import FIXTURES
from yarn.extract.schema import STATUS_RANK
from yarn.graph.db import driver
from yarn.ingest.pipeline import read_jsonl
from yarn.resolve.names import normalise
from yarn.resolve.resolve import ENTITIES

CONNECT_Q = re.compile(r"\b(connect\w*|link\w*|ties?|tied|relat\w*|between)\b", re.I)
MAX_NGRAM = 6
PER_HOP = 3  # evidence chunks added to the candidate pool per path hop


@dataclass
class GraphContext:
    linked: dict[str, str] = field(default_factory=dict)  # entity id -> the query words that linked it
    entities: set[str] = field(default_factory=set)  # entity ids in the subgraph (seeds included)
    claim_ids: set[str] = field(default_factory=set)
    boost: dict[str, float] = field(default_factory=dict)  # chunk id -> 1.0 or 0.5
    paths: list[dict] = field(default_factory=list)
    path_chunks: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def alias_index() -> dict[str, set[str]]:
    """normalised name -> entity ids. Skips generic bodies ("US authorities") and placeholders."""
    ents = [e for e in read_jsonl(ENTITIES) if not e["generic"] and not e["placeholder"]]
    by_canon = {e["canonical_name"]: e for e in ents}
    idx: dict[str, set[str]] = {}

    def add(name: str, e: dict) -> None:
        n = normalise(name, e["type"])
        if len(n) >= 3:
            idx.setdefault(n, set()).add(e["id"])

    for e in ents:
        for name in [e["canonical_name"], *e["aliases"]]:
            add(name, e)
    for path in (FIXTURES / "aliases.yaml", FIXTURES.parent / "aliases_extra.yaml"):
        for rec in yaml.safe_load(path.read_text()):
            if rec["canonical"] in by_canon:
                for name in rec.get("aliases") or []:
                    add(name, by_canon[rec["canonical"]])
    return idx


def link_entities(query: str) -> dict[str, str]:
    """Longest-match-first n-gram linking: exact normalised match, then fuzzy (ratio >= 90)."""
    idx = alias_index()
    toks = normalise(query).split()
    used = [False] * len(toks)
    out: dict[str, str] = {}
    for n in range(min(MAX_NGRAM, len(toks)), 0, -1):
        for i in range(len(toks) - n + 1):
            if any(used[i : i + n]):
                continue
            gram = " ".join(toks[i : i + n])
            hits = idx.get(gram)
            if not hits and (n >= 2 or len(gram) >= 6):
                best = max(
                    ((k, fuzz.ratio(gram, k)) for k in idx if abs(len(k.split()) - n) <= 0),
                    key=lambda x: x[1],
                    default=(None, 0),
                )
                if best[1] >= 90:
                    hits = idx[best[0]]
            if hits:
                for eid in hits:
                    out.setdefault(eid, gram)
                used[i : i + n] = [True] * n
    return out


def statuses_at_least(min_status: str) -> list[str]:
    return [s for s, r in STATUS_RANK.items() if r >= STATUS_RANK[min_status]]


@lru_cache(maxsize=1024)
def expand(query: str, hops: int = 1, min_status: str = "reported", paths: bool = True) -> GraphContext:
    ctx = GraphContext(linked=link_entities(query))
    if not ctx.linked:
        return ctx
    seeds = list(ctx.linked)
    ok = statuses_at_least(min_status)
    with driver().session() as s:
        rec = s.run(
            f"""
            MATCH (seed:Entity) WHERE seed.id IN $seeds
            OPTIONAL MATCH (seed)-[ys:YARN*1..{int(hops)}]-(n:Entity)
            WHERE all(y IN ys WHERE y.status IN $ok)
            WITH collect(DISTINCT seed.id) AS seed_ids, collect(DISTINCT n.id) AS near, collect(ys) AS walks
            RETURN seed_ids + near AS ents, [w IN walks | [y IN w | y.claim_ids]] AS claim_lists
            """,
            seeds=seeds,
            ok=ok,
        ).single()
        ctx.entities = set(rec["ents"])
        ctx.claim_ids = {cid for walk in rec["claim_lists"] for ids in walk for cid in ids}
        for r in s.run(
            "MATCH (k:Chunk)-[:MENTIONS]->(e:Entity) WHERE e.id IN $ents RETURN DISTINCT k.id AS id",
            ents=list(ctx.entities),
        ):
            ctx.boost[r["id"]] = 0.5
        for r in s.run(
            "MATCH (c:Claim)-[:SUPPORTED_BY]->(k:Chunk) WHERE c.id IN $ids RETURN DISTINCT k.id AS id",
            ids=list(ctx.claim_ids),
        ):
            ctx.boost[r["id"]] = 1.0
        if paths and len(seeds) >= 2 and CONNECT_Q.search(query):
            ctx.paths, ctx.path_chunks = connection_paths(s, seeds, ok)
            for cid in ctx.path_chunks:
                ctx.boost[cid] = 1.0
    return ctx


def connection_paths(session, seeds: list[str], ok: list[str], max_hops: int = 4):
    """§7.6 shortest paths between every pair of linked entities, and their evidence chunks."""
    out, chunks = [], []
    for i, a in enumerate(seeds):
        for b in seeds[i + 1 :]:
            res = session.run(
                f"""
                MATCH (a:Entity {{id: $a}}), (b:Entity {{id: $b}})
                MATCH p = allShortestPaths((a)-[:YARN*..{max_hops}]-(b))
                WHERE all(y IN relationships(p) WHERE y.status IN $ok)
                RETURN [n IN nodes(p) | n.canonical_name] AS nodes,
                       [y IN relationships(p) | {{from: startNode(y).canonical_name, predicate: y.predicate,
                         to: endNode(y).canonical_name, status: y.status, n_sources: y.n_sources,
                         claim_ids: y.claim_ids}}] AS hops
                LIMIT 5
                """,
                a=a,
                b=b,
                ok=ok,
            )
            for r in res:
                out.append({"nodes": r["nodes"], "hops": r["hops"]})
    # a few pieces of evidence per hop (strongest status first), not every syndicated retelling
    for p in out:
        for h in p["hops"]:
            ev = session.run(
                "MATCH (c:Claim)-[e:SUPPORTED_BY]->(k:Chunk) WHERE c.id IN $ids "
                "RETURN k.id AS id, e.status AS status",
                ids=h["claim_ids"],
            ).data()
            ev.sort(key=lambda r: -STATUS_RANK[r["status"]])
            for r in ev[:PER_HOP]:
                if r["id"] not in chunks:
                    chunks.append(r["id"])
    return out, chunks
