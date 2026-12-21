"""Leiden on a toy graph, and the global map step's id filtering (no LLM)."""

from yarn.graph.communities import colour_map, detect


def _edge(s, o, n=1):
    return {"subject": s, "object": o, "n_sources": n, "id": f"y_{s}{o}", "claim_ids": []}


def test_leiden_splits_two_triangles_joined_by_one_thread():
    yarn = [
        _edge("a", "b"),
        _edge("b", "c"),
        _edge("a", "c"),
        _edge("d", "e"),
        _edge("e", "f"),
        _edge("d", "f"),
    ]
    yarn.append(_edge("c", "d"))  # the bridge
    comms, modularity = detect(yarn)
    assert sorted(map(sorted, comms)) == [["a", "b", "c"], ["d", "e", "f"]]
    assert modularity > 0.3
    assert detect(yarn) == detect(yarn)  # fixed seed: deterministic


def test_colour_map_reads_entities_per_community():
    data = {"communities": [{"id": "c0", "entities": ["a", "b"]}, {"id": "c1", "entities": ["c"]}]}
    assert colour_map(data) == {"a": "c0", "b": "c0", "c": "c1"}


def test_map_step_drops_ids_outside_the_community(monkeypatch):
    import yarn.answer.global_ask as g

    def fake(purpose, system, tool, user, max_tokens):
        return {
            "relevance": 80,
            "points": [
                {"point": "kept", "claim_ids": ["cl_aaaaaaaaaaaa", "cl_ffffffffffff"]},
                {"point": "invented", "claim_ids": ["cl_ffffffffffff"]},
            ],
        }

    monkeypatch.setattr(g, "_cached_call", fake)
    c = {"id": "c0", "title": "t", "summary": "s", "claim_ids": ["cl_aaaaaaaaaaaa"]}
    out = g.map_community("q", c, {"cl_aaaaaaaaaaaa": "line"})
    assert out["points"] == [{"point": "kept", "claim_ids": ["cl_aaaaaaaaaaaa"]}]
