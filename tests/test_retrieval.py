import math

import pytest

from yarn.evaluation.metrics import dcg, judged_at, mrr, ndcg_at, recall_at
from yarn.retrieval.fuse import rrf, weighted


def test_rrf_by_hand():
    fused = dict(rrf(["a", "b", "c"], ["b", "d"]))
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)  # rank 2 in one list, rank 1 in the other
    assert fused["a"] == pytest.approx(1 / 61)
    assert max(fused, key=fused.get) == "b"


def test_weighted_fusion_normalises_each_list():
    # raw BM25 scores (~10s) would swamp cosine scores (~0.8) without min-max normalisation
    out = dict(weighted([[("a", 20.0), ("b", 10.0)], [("b", 0.9), ("a", 0.7)]], [0.5, 0.5]))
    assert out["a"] == pytest.approx(0.5) and out["b"] == pytest.approx(0.5)


def test_metrics_by_hand():
    grades = {"x": 2, "y": 1, "z": 2}
    ranked = ["y", "x", "q"]
    assert mrr(ranked, grades) == 0.5
    assert recall_at(ranked, grades) == 0.5
    ideal = dcg([2, 2, 1])
    got = (2**1 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3)
    assert ndcg_at(ranked, grades) == pytest.approx(got / ideal)
    assert judged_at(ranked, grades) == pytest.approx(2 / 3)
    assert math.isnan(recall_at(ranked, {"y": 1}))


def test_entity_linking_on_gold_phrasings():
    from yarn.resolve.resolve import ENTITIES

    if not ENTITIES.exists():
        pytest.skip("run pin resolve first")
    from yarn.ingest.pipeline import read_jsonl
    from yarn.retrieval.graph_expand import link_entities

    names = {e["id"]: e["canonical_name"] for e in read_jsonl(ENTITIES)}

    def linked(q):
        return {names[i] for i in link_entities(q)}

    assert linked("Huang Le") == {"Alice Huang"}  # alias from aliases.yaml
    assert linked("How is Jensen Huang connected to Sam Shao?") == {"Jensen Huang", "Shuwei Shao"}
    assert "Yih-Shyan Liaw" in linked("What sentence did Wally Liaw receive?")
    assert "Alice Huang" not in linked("Jensen Huang testified")  # longest match wins over the surname


def test_bm25_params_apply_at_query_time(full_corpus):
    from yarn.retrieval.search import bm25_index, bm25_ranked

    a = bm25_ranked("Speedmatrix re-export", 5, k1=0.5, b=0.25)
    b = bm25_ranked("Speedmatrix re-export", 5)
    assert a and b and bm25_index().k1 == 1.2  # restored after the call
    assert [s for _, s in a] != [s for _, s in b]


@pytest.mark.neo4j
def test_hybrid_and_graph_modes(neo4j_up):
    from yarn.retrieval.search import search_debug

    hits, _ = search_debug("Speedmatrix re-export investigation", mode="hybrid", k=10)
    assert len(hits) == 10 and all("rrf" in h["components"] for h in hits)
    hits, info = search_debug("How is Jensen Huang connected to Sam Shao?", mode="graph", k=10)
    assert info["paths"] and any(h["components"].get("boost") == 1.0 for h in hits)
