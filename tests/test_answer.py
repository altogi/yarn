"""Ask mode plumbing that needs no LLM: dates, claim lines, citation checking, answer sentences."""

from yarn.answer.ask import finish
from yarn.answer.context import Block, Context, as_of_from_question, claim_line
from yarn.evaluation.answers import sentences


def test_question_dates_become_event_cutoffs():
    assert as_of_from_question("What had the board said before 23 November 2026?") == "2026-11-22"
    assert as_of_from_question("before December 8, 2026") == "2026-12-07"
    assert as_of_from_question("before Christmas") is None
    assert as_of_from_question("Who is Alice Huang?") is None


def test_claim_line_keeps_status_attribution_and_disputes():
    names = {"e1": "Alice Huang", "e2": "Chinese intelligence services"}
    cl = {
        "subject": "e1",
        "predicate": "ALLEGED_INTELLIGENCE_ASSET_OF",
        "object": "e2",
        "qualifier": None,
        "value": None,
        "status": "alleged_by_officials",
        "n_sources": 12,
        "first_reported_at": "2026-10-01",
        "support": [{"attributed_to": "US officials", "outlet": "AP"}],
        "dispute": [{"attributed_to": "Chinese embassy", "outlet": "Reuters"}],
        "value_conflict": False,
    }
    line = claim_line(cl, names)
    assert "alleged_by_officials; 12 sources; per US officials" in line
    cl2 = {**cl, "predicate": "DIVERTED_TO", "status": "charged", "dispute": []}
    assert "(charged: alleged in a charging document;" in claim_line(cl2, names)
    assert "disputed by Chinese embassy" in line


def _ctx():
    blocks = [
        Block(
            "C1",
            "chunk",
            "text (AP, 2026-12-08)",
            {"chunk_id": "c1", "article_id": "a1", "start": 0, "end": 4},
        ),
        Block(
            "K1",
            "claim",
            "Shao ACTED_FOR Megaspeed (charged)",
            {"claim_id": "cl1", "edge_id": "y_1", "subject": "e1", "object": "e2"},
        ),
        Block(
            "K2",
            "claim",
            "Shao CHARGED_IN case (charged)",
            {"claim_id": "cl2", "edge_id": "y_2", "subject": "e1", "object": "e3"},
        ),
    ]
    return Context("q", None, blocks, {}, [], {"y_1"})


def test_finish_drops_invented_ids_and_maps_claims_to_edges():
    raw = {
        "answer_markdown": "Shao allegedly acted for Megaspeed [K1][C1]. He is charged [K2]. Also [K9].",
        "citations": ["K1", "C1", "K2", "K9", "C7"],  # C7 is listed but never used in the text
        "abstained": False,
        "missing": None,
    }
    out = finish(_ctx(), raw)
    assert out["citations"] == ["K1", "C1", "K2"]
    assert out["unknown_citations"] == ["K9"]
    assert out["used_claim_ids"] == ["cl1", "cl2"]
    assert out["path"] == ["y_1"]  # path edges win over other cited edges
    assert set(out["sources"]) == {"K1", "C1", "K2"}
    assert out["subgraph"] == {"node_ids": ["e1", "e2", "e3"], "edge_ids": ["y_1", "y_2"]}


def test_sentences_split_bullets_and_sentences():
    md = "Megaspeed is the link [K1].\n\n- **Case:** Shao is charged [K2]. He is a fugitive [C1].\n- Done."
    assert sentences(md) == [
        "Megaspeed is the link [K1].",
        "**Case:** Shao is charged [K2].",
        "He is a fugitive [C1].",
        "Done.",
    ]
