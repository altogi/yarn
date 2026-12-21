import pytest

from yarn.config import DATA, PROCESSED, ROOT

# Tests with real numbers (the expected board, retrieval on the gold phrasings) need the full local
# corpus (data/, never committed). In CI and fresh clones they skip; the demo corpus has its own gate
# (scripts/ci_eval.py).
FULL_CORPUS = DATA == (ROOT / "data").resolve() and (PROCESSED / "chunks.jsonl").exists()


@pytest.fixture(scope="session")
def full_corpus():
    if not FULL_CORPUS:
        pytest.skip("needs the full local corpus in data/ (pin ingest/extract/resolve/load)")
    return True


@pytest.fixture(scope="session")
def neo4j_up(full_corpus):
    from yarn.graph.db import ping

    if not ping():
        pytest.skip("Neo4j not running")
    return True
