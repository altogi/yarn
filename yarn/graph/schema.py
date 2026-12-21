"""Constraints and indexes (PROJECT_YARN.md §7.5)."""

from __future__ import annotations

from yarn.graph.db import driver

SCHEMA = [
    "CREATE CONSTRAINT article_id IF NOT EXISTS FOR (a:Article) REQUIRE a.id IS UNIQUE",
    "CREATE CONSTRAINT chunk_id   IF NOT EXISTS FOR (c:Chunk)   REQUIRE c.id IS UNIQUE",
    "CREATE CONSTRAINT entity_id  IF NOT EXISTS FOR (e:Entity)  REQUIRE e.id IS UNIQUE",
    "CREATE CONSTRAINT claim_id   IF NOT EXISTS FOR (c:Claim)   REQUIRE c.id IS UNIQUE",
    "CREATE FULLTEXT INDEX chunk_text IF NOT EXISTS FOR (c:Chunk) ON EACH [c.text]",
    "CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS FOR (c:Chunk) ON c.embedding "
    "OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}",
]


def ensure_schema() -> None:
    with driver().session() as s:
        for q in SCHEMA:
            s.run(q)
        s.run("CALL db.awaitIndexes(60)")
