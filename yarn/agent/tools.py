"""The investigator's tools (PROJECT_YARN.md §13). All read-only; each returns JSON-able data plus the
entity and claim ids it touched (keys starting with "_"), so the UI can pulse them on the board.

Ids the model can cite: chunk ids ("a_…_c003") and claim ids ("cl_…").
"""

from __future__ import annotations

import re
import time

from neo4j import unit_of_work

from yarn.answer.context import claim_line
from yarn.api.store import store
from yarn.graph.db import driver
from yarn.resolve.names import normalise
from yarn.retrieval.graph_expand import alias_index, link_entities, statuses_at_least

MAX_HOPS_NEIGHBORS = 2
MAX_HOPS_PATH = 4
CYPHER_LIMIT = 50
CYPHER_TIMEOUT_S = 5
# Guardrail 1: reject anything that could write. Guardrail 2: the query runs in a read transaction.
WRITE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|FOREACH)\b"
    r"|\bCALL\s+(?!db\.index\.(?:fulltext|vector)\.query)",
    re.I,
)


def is_read_only(query: str) -> bool:
    return WRITE.search(query) is None


def with_limit(query: str, limit: int = CYPHER_LIMIT) -> str:
    """Append a LIMIT, or lower one that is too high."""
    q = query.strip().rstrip(";")
    m = re.search(r"\bLIMIT\s+(\d+)\s*$", q, re.I)
    if m:
        return q[: m.start(1)] + str(min(int(m.group(1)), limit))
    return f"{q} LIMIT {limit}"


def _names() -> dict[str, str]:
    return {e: v["canonical_name"] for e, v in store().entities.items()}


def _claims_by_id() -> dict[str, dict]:
    claims, _ = store().snapshot(None)
    return {c["id"]: c for c in claims}


def resolve_entity(ref: str) -> tuple[str | None, list[str]]:
    """An entity id, or a name/alias the alias index knows. Returns (id, other candidates)."""
    ents = store().entities
    if ref in ents:
        return ref, []
    n = normalise(ref)
    hits = alias_index().get(n)
    if not hits:  # a prefix of a canonical name: "United States v. Liaw" -> "United States v. Liaw, et al."
        pref = [
            e
            for e, v in ents.items()
            if len(n) >= 6 and normalise(v["canonical_name"], v["type"]).startswith(n)
        ]
        hits = set(pref) or set(link_entities(ref))  # last resort: n-gram linking inside the string
    hits = sorted(hits)
    return (hits[0], hits[1:]) if hits else (None, [])


def search(query: str, mode: str = "hybrid") -> dict:
    """BM25, dense or hybrid (fused + reranked + graph-aware) search over chunks; top 10."""
    from yarn.retrieval.search import search_debug

    m = {"bm25": "bm25", "dense": "dense"}.get(mode, "graph")
    hits, _ = search_debug(query, mode=m, k=10)
    st = store()
    out, ents, cls = [], set(), set()
    for h in hits:
        ents.update(st.chunk_entities.get(h["chunk_id"], []))
        cls.update(st.chunk_claims.get(h["chunk_id"], []))
        out.append(
            {
                "chunk_id": h["chunk_id"],
                "article_id": h["article_id"],
                "outlet": h["outlet"],
                "date": h["published_at"],
                "title": h["title"],
                "text": h["text"][:900],
            }
        )
    return {"results": out, "_entity_ids": sorted(ents), "_claim_ids": sorted(cls)}


def graph_neighbors(entity: str, hops: int = 1, min_status: str = "reported") -> dict:
    """Claims around a card, up to 2 hops, at or above a status."""
    eid, others = resolve_entity(entity)
    if eid is None:
        return {"error": f"no entity matches {entity!r}"}
    hops = max(1, min(int(hops), MAX_HOPS_NEIGHBORS))
    with driver().session() as s:
        rows = s.run(
            f"""MATCH (a:Entity {{id: $id}})-[ys:YARN*1..{hops}]-(:Entity)
                WHERE all(y IN ys WHERE y.status IN $ok)
                UNWIND ys AS y RETURN DISTINCT y.claim_ids AS ids""",
            id=eid,
            ok=statuses_at_least(min_status),
        ).data()
    by_id, names = _claims_by_id(), _names()
    ids = sorted({c for r in rows for c in r["ids"] if c in by_id})
    claims = [{"claim_id": c, "claim": claim_line(by_id[c], names)} for c in ids][:60]
    return {
        "entity": {"id": eid, "name": names[eid]},
        "other_matches": [{"id": o, "name": names[o]} for o in others],
        "claims": claims,
        "_entity_ids": sorted({by_id[c["claim_id"]][k] for c in claims for k in ("subject", "object")}),
        "_claim_ids": [c["claim_id"] for c in claims],
    }


def graph_path(a: str, b: str, max_hops: int = 4, min_status: str = "reported") -> dict:
    """Shortest paths between two entities, each hop with its status and claim ids."""
    ea, _ = resolve_entity(a)
    eb, _ = resolve_entity(b)
    if ea is None or eb is None:
        return {"error": f"no entity matches {a if ea is None else b!r}"}
    max_hops = max(1, min(int(max_hops), MAX_HOPS_PATH))
    with driver().session() as s:
        rows = s.run(
            f"""MATCH (x:Entity {{id: $a}}), (y:Entity {{id: $b}})
                MATCH p = allShortestPaths((x)-[:YARN*..{max_hops}]-(y))
                WHERE all(r IN relationships(p) WHERE r.status IN $ok)
                RETURN [n IN nodes(p) | n.id] AS nodes,
                       [r IN relationships(p) | {{from: startNode(r).canonical_name, predicate: r.predicate,
                         to: endNode(r).canonical_name, status: r.status, n_sources: r.n_sources,
                         disputed: r.disputed, claim_ids: r.claim_ids}}] AS hops
                LIMIT 5""",
            a=ea,
            b=eb,
            ok=statuses_at_least(min_status),
        ).data()
    return {
        "paths": rows,
        "_entity_ids": sorted({n for r in rows for n in r["nodes"]}),
        "_claim_ids": sorted({c for r in rows for h in r["hops"] for c in h["claim_ids"]}),
    }


def cypher_read(query: str) -> dict:
    """Free-form read-only Cypher. Writes are rejected; a LIMIT and a 5-second timeout are enforced."""
    if not is_read_only(query):
        return {"error": "rejected: read queries only (no CREATE/MERGE/DELETE/SET/REMOVE/DROP/CALL)"}
    q = with_limit(query)
    t0 = time.perf_counter()
    try:

        @unit_of_work(timeout=CYPHER_TIMEOUT_S)
        def work(tx):
            return tx.run(q).data()

        with driver().session(default_access_mode="READ") as s:
            rows = s.execute_read(work)  # a read transaction: the server refuses writes too
    except Exception as e:  # syntax errors, timeouts: tell the model, don't crash the loop
        return {"error": f"{type(e).__name__}: {str(e)[:300]}", "query": q}
    return {"query": q, "rows": rows, "ms": round((time.perf_counter() - t0) * 1000)}


def get_article(article_id: str) -> dict:
    """Summary, excerpts, and the claims this article supports."""
    try:
        a = store().article(article_id)
    except KeyError:
        return {"error": f"no article {article_id!r}"}
    by_id, names = _claims_by_id(), _names()
    return {
        **{k: a.get(k) for k in ("id", "outlet", "published_at", "title", "url", "summary", "excerpts")},
        "claims": [
            {"claim_id": c, "claim": claim_line(by_id[c], names)} for c in a["claim_ids"] if c in by_id
        ][:40],
        "_entity_ids": a["entity_ids"],
        "_claim_ids": a["claim_ids"],
    }


def get_claim(claim_id: str) -> dict:
    """Full evidence for one claim: every supporting and disputing quote with outlet and date."""
    c = _claims_by_id().get(claim_id)
    if c is None:
        return {"error": f"no claim {claim_id!r}"}

    def ev(e: dict) -> dict:
        return {
            k: e.get(k) for k in ("quote", "status", "attributed_to", "outlet", "published_at", "chunk_id")
        }

    return {
        "claim_id": claim_id,
        "claim": claim_line(c, _names()),
        "supporting": [ev(e) for e in c["support"]][:12],
        "disputing": [ev(e) for e in c["dispute"]][:8],
        "_entity_ids": [c["subject"], c["object"]],
        "_claim_ids": [claim_id],
    }


TOOLS = {f.__name__: f for f in (search, graph_neighbors, graph_path, cypher_read, get_article, get_claim)}

_STATUS = [
    "reported",
    "alleged_by_officials",
    "charged",
    "confirmed_by_party",
    "admitted",
    "pleaded_guilty",
    "convicted",
]


def _schema(name: str, description: str, props: dict) -> dict:
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": list(props),
            "properties": props,
        },
    }


SCHEMAS = [
    _schema(
        "search",
        "Search article passages; top 10 chunks (chunk_id, article_id, outlet, date, text). mode: bm25 for exact "
        "names and words, dense for meaning, hybrid (best) for fused + reranked + graph-aware.",
        {"query": {"type": "string"}, "mode": {"type": "string", "enum": ["bm25", "dense", "hybrid"]}},
    ),
    _schema(
        "graph_neighbors",
        "Claims around an entity (a name or id), 1-2 hops, at or above min_status. Each claim line carries its "
        "status, number of independent sources, attribution, disputes and conflicting figures.",
        {
            "entity": {"type": "string"},
            "hops": {"type": "integer", "enum": [1, 2]},
            "min_status": {"type": "string", "enum": _STATUS},
        },
    ),
    _schema(
        "graph_path",
        "Shortest paths (≤4 hops) between two entities; each hop has predicate, status, n_sources, disputed and "
        "claim_ids.",
        {
            "a": {"type": "string"},
            "b": {"type": "string"},
            "max_hops": {"type": "integer", "enum": [1, 2, 3, 4]},
        },
    ),
    _schema(
        "cypher_read",
        "Read-only Cypher. Nodes: Entity(id, canonical_name, type), Claim(id, predicate, status, n_sources, "
        "disputed, value, qualifier), Chunk(id, text), Article(id, outlet, published_at, title). Relationships: "
        "(Claim)-[:SUBJECT|OBJECT]->(Entity), (Claim)-[:SUPPORTED_BY|DISPUTED_BY {status, quote}]->(Chunk), "
        "(Chunk)-[:PART_OF]->(Article), (Chunk)-[:MENTIONS]->(Entity), (Entity)-[:YARN {predicate, status, "
        "n_sources, claim_ids}]->(Entity). At most 50 rows, 5 seconds.",
        {"query": {"type": "string"}},
    ),
    _schema(
        "get_article",
        "One article: outlet, date, summary, excerpts and the claims it supports.",
        {"article_id": {"type": "string"}},
    ),
    _schema(
        "get_claim",
        "One claim with every supporting and disputing quote (outlet, date, chunk_id).",
        {"claim_id": {"type": "string"}},
    ),
]
