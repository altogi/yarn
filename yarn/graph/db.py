"""Neo4j driver helpers."""

from __future__ import annotations

from functools import lru_cache

from neo4j import Driver, GraphDatabase

from yarn.config import settings


@lru_cache(maxsize=1)
def driver() -> Driver:
    return GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password))


def ping() -> bool:
    try:
        driver().verify_connectivity()
        with driver().session() as s:
            return s.run("RETURN 1 AS x").single()["x"] == 1
    except Exception:
        return False
