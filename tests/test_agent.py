"""Agent plumbing that needs no LLM: guardrails, entity resolution, citation grouping, pruning, SSE."""

import json

import pytest
from fastapi.testclient import TestClient

from yarn.agent.loop import _prune, cited_sentences, normalise_cites
from yarn.agent.tools import is_read_only, with_limit
from yarn.resolve.resolve import ENTITIES


@pytest.mark.parametrize(
    "q,ok",
    [
        ("MATCH (e:Entity) RETURN e.canonical_name", True),
        ("CALL db.index.fulltext.queryNodes('chunk_text', 'Shao') YIELD node RETURN node.id", True),
        ("MATCH (n) SET n.flag = true", False),
        ("MATCH (n) DETACH DELETE n", False),
        ("MERGE (x:Entity {id: 'e'})", False),
        ("CREATE (x:Entity)", False),
        ("CALL apoc.periodic.iterate('a', 'b', {})", False),
        ("LOAD CSV FROM 'file:///x' AS r RETURN r", False),
        ("match (n) remove n.x", False),
    ],
)
def test_cypher_guardrail_is_checked_on_text(q, ok):  # nothing here touches the database
    assert is_read_only(q) is ok


def test_with_limit_adds_or_lowers():
    assert with_limit("MATCH (n) RETURN n") == "MATCH (n) RETURN n LIMIT 50"
    assert with_limit("MATCH (n) RETURN n LIMIT 500;") == "MATCH (n) RETURN n LIMIT 50"
    assert with_limit("MATCH (n) RETURN n LIMIT 5") == "MATCH (n) RETURN n LIMIT 5"


def test_citations_after_the_full_stop_move_inside_and_lead_ins_borrow():
    md = "- **Chang, 53.** He was a manager. [a_262b2fd426c3_c000] He fled. [cl_668b01ea0862]\nFraming."
    assert normalise_cites(md).startswith("- **Chang, 53.** He was a manager [a_262b2fd426c3_c000].")
    triples = cited_sentences(md)
    assert triples[0][1] == ["a_262b2fd426c3_c000"]
    assert triples[1] == ("He fled [cl_668b01ea0862].", ["cl_668b01ea0862"], True)
    assert triples[2] == ("Framing.", [], False)


def test_prune_removes_sentences_and_empty_bullets():
    md = "- **Lead.** Unsupported claim [cl_000000000000].\n- Kept [cl_111111111111].\nEnd."
    out = _prune(md, [{"sentence": "**Lead.** Unsupported claim [cl_000000000000]."}])
    assert out == "- Kept [cl_111111111111].\nEnd."


@pytest.mark.skipif(not ENTITIES.exists(), reason="run the pipeline first")
def test_resolve_entity_prefers_whole_names():
    from yarn.agent.tools import resolve_entity
    from yarn.api.store import store

    names = {e: v["canonical_name"] for e, v in store().entities.items()}
    assert names[resolve_entity("United States v. Liaw")[0]] == "United States v. Liaw, et al."
    assert names[resolve_entity("Wally Liaw")[0]] == "Yih-Shyan Liaw"
    assert names[resolve_entity("Sam Shao")[0]] == "Shuwei Shao"
    assert resolve_entity("Nobody Atall")[0] is None


@pytest.mark.skipif(not ENTITIES.exists(), reason="run the pipeline first")
def test_investigate_streams_server_sent_events(monkeypatch):
    import yarn.agent.loop as loop
    from yarn.api.app import app

    def fake(task, budget=None):
        yield {"type": "plan", "task": task, "sub_questions": ["a"]}
        yield {"type": "final", "answer_markdown": "x", "verified": True}

    monkeypatch.setattr(loop, "investigate", fake)
    r = TestClient(app).post("/investigate", json={"task": "Who is charged?"})
    assert r.headers["content-type"].startswith("text/event-stream")
    blocks = [b for b in r.text.split("\n\n") if b]
    assert blocks[0].startswith("event: plan\ndata: ")
    assert json.loads(blocks[1].split("data: ", 1)[1])["type"] == "final"
    assert TestClient(app).post("/investigate", json={"task": "x"}).status_code == 422


def test_prune_takes_borrowers_with_the_dropped_sentence():
    md = (
        "- US officials allege X. China disputes this. Nothing formal is confirmed [cl_000000000000].\n"
        "- Kept [cl_111111111111]."
    )
    out = _prune(md, [{"sentence": "Nothing formal is confirmed [cl_000000000000]."}])
    assert out == "- Kept [cl_111111111111]."
