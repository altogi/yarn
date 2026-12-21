import pytest
from fastapi.testclient import TestClient

from yarn.resolve.resolve import ENTITIES

pytestmark = pytest.mark.skipif(not ENTITIES.exists(), reason="run the pipeline first")


@pytest.fixture(scope="module")
def client():
    from yarn.api.app import app

    return TestClient(app)


def _id(client, name):
    g = client.get("/graph").json()
    return next(n["id"] for n in g["nodes"] if n["label"] == name)


def test_articles_fold_copies_and_sort_newest_first(client):
    arts = client.get("/articles").json()
    dates = [a["published_at"] for a in arts]
    assert dates == sorted(dates, reverse=True)
    assert any(a["copies"] for a in arts)
    copy_ids = {c["id"] for a in arts for c in a["copies"]}
    assert not copy_ids & {a["id"] for a in arts}
    assert client.get("/articles", params={"from": "2026-12-01"}).json()[-1]["published_at"] >= "2026-12-01"


def test_article_detail_links_to_board(client):
    arts = client.get("/articles").json()
    a = next(a for a in arts if a["outlet"] == "Al Jazeera" and a["published_at"] == "2026-12-08")
    d = client.get(f"/articles/{a['id']}").json()
    assert d["summary"] and d["excerpts"] and d["edge_ids"] and d["entity_ids"]
    for e in d["evidence"]:  # offsets point at the quote in the article text
        assert d["text"][e["start"] : e["end"]] == e["quote"]
    assert client.get("/articles/nope").status_code == 404


def test_graph_timeline_and_status_filter(client):
    full = client.get("/graph").json()
    assert len(full["edges"]) > 100  # 109 after the Phase 7 date fix
    early = client.get("/graph", params={"as_of": "2026-06-30"}).json()
    assert 0 < len(early["edges"]) < len(full["edges"])
    assert all(e["first_reported_at"] <= "2026-06-30" for e in early["edges"])
    strong = client.get("/graph", params={"min_status": "charged"}).json()
    assert all(e["status"] not in ("reported", "alleged_by_officials") for e in strong["edges"])
    assert client.get("/graph", params={"min_status": "rumoured"}).status_code == 422


def test_timeline_status_can_only_grow(client):
    """Liaw: charged in March 2026; Shao's charge appears only from 8 Dec 2026."""
    shao = _id(client, "Shuwei Shao")
    before = client.get("/graph", params={"as_of": "2026-12-07"}).json()
    after = client.get("/graph", params={"as_of": "2026-12-08"}).json()
    assert not any(e["source"] == shao and e["predicate"] == "CHARGED_IN" for e in before["edges"])
    assert any(e["source"] == shao and e["predicate"] == "CHARGED_IN" for e in after["edges"])


def test_entity_and_evidence(client):
    alice = _id(client, "Alice Huang")
    e = client.get(f"/entities/{alice}").json()
    assert "EXECUTIVE_OF" in e["claims_by_predicate"]
    edge = next(c["edge_id"] for c in e["claims_by_predicate"]["ALLEGED_INTELLIGENCE_ASSET_OF"])
    ev = client.get(f"/edges/{edge}/evidence").json()
    assert ev["edge"]["status"] == "alleged_by_officials" and ev["edge"]["disputed"]
    assert any(c["disputing"] for c in ev["claims"])
    assert all(s["quote"] and s["outlet"] and s["url"] for c in ev["claims"] for s in c["supporting"])
    assert client.get("/edges/y_nope/evidence").status_code == 404


@pytest.mark.neo4j
def test_graph_matches_neo4j_yarn(client, neo4j_up):
    from yarn.graph.db import driver

    with driver().session() as s:
        ids = {r["id"] for r in s.run("MATCH ()-[y:YARN]->() RETURN y.id AS id")}
    assert ids == {e["id"] for e in client.get("/graph").json()["edges"]}


@pytest.mark.neo4j
def test_search_debug_fields(client, neo4j_up):
    r = client.get("/search", params={"q": "Speedmatrix re-export", "mode": "graph", "debug": "true"}).json()
    d = r["results"][0]["debug"]
    for k in ("bm25_rank", "bm25_score", "dense_rank", "dense_score", "rrf", "rerank", "boost", "final_rank"):
        assert k in d
    assert r["results"][0]["entity_ids"]
    assert client.get("/search", params={"q": "x", "mode": "nope"}).status_code == 422
