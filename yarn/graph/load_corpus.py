"""MERGE Article and Chunk nodes (idempotent: ids are content hashes)."""

from __future__ import annotations

from yarn.graph.db import driver
from yarn.graph.schema import ensure_schema

ARTICLE_FIELDS = [
    "url",
    "canonical_url",
    "outlet",
    "title",
    "published_at",
    "summary",
    "paywalled",
    "tier",
    "syndicated_from",
]


def load_corpus(articles: list[dict], chunks: list[dict], batch: int = 500) -> dict:
    ensure_schema()
    with driver().session() as s:
        s.run(
            "UNWIND $rows AS r MERGE (a:Article {id: r.id}) SET a += r.props",
            rows=[{"id": a["id"], "props": {k: a.get(k) for k in ARTICLE_FIELDS}} for a in articles],
        )
        for i in range(0, len(chunks), batch):
            s.run(
                """UNWIND $rows AS r
                   MERGE (c:Chunk {id: r.id})
                   SET c.article_id = r.article_id, c.position = r.position, c.text = r.text,
                       c.char_start = r.char_start, c.char_end = r.char_end
                   WITH c, r MATCH (a:Article {id: r.article_id}) MERGE (c)-[:PART_OF]->(a)""",
                rows=chunks[i : i + batch],
            )
        s.run("CALL db.awaitIndexes(60)")
        n_a = s.run("MATCH (a:Article) RETURN count(a) AS n").single()["n"]
        n_c = s.run("MATCH (c:Chunk) RETURN count(c) AS n").single()["n"]
    return {"articles": n_a, "chunks": n_c}


def fulltext_search(query: str, k: int = 10) -> list[tuple[str, float]]:
    """Neo4j's Lucene full-text index. Lucene query syntax, so escape special characters."""
    import re

    q = re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", query)
    with driver().session() as s:
        rows = s.run(
            "CALL db.index.fulltext.queryNodes('chunk_text', $q) YIELD node, score "
            "RETURN node.id AS id, score ORDER BY score DESC, id LIMIT $k",
            q=q,
            k=k,
        )
        return [(r["id"], r["score"]) for r in rows]
