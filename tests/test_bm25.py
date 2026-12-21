import math

import pytest

from yarn.retrieval.bm25 import BM25
from yarn.retrieval.oracle import compare
from yarn.retrieval.tokenize import tokenize

DOCS = {
    "d1": "Megaspeed bought Nvidia H100 servers through Speedmatrix in Malaysia.",
    "d2": "Super Micro co-founder Wally Liaw was charged in New York.",
    "d3": "Nvidia said Megaspeed was on its no-sell list. Megaspeed denies wrongdoing.",
    "d4": "Singapore police interviewed Alice Huang, then chief executive of Megaspeed.",
    "d5": "The weather in Santa Clara was mild.",
}


@pytest.fixture
def idx():
    return BM25().fit(list(DOCS), list(DOCS.values()))


def test_tokenizer_keeps_chip_names_and_drops_stopwords():
    assert tokenize("The H100 and B200 chips") == ["h100", "b200", "chips"]
    assert tokenize("charged charges charging", stem=True) == ["charg"] * 3


def test_hand_computed_score(idx):
    # "speedmatrix" occurs once, only in d1.
    e = idx.explain("Speedmatrix", "d1")
    N, n = 5, 1
    idf = math.log(1 + (N - n + 0.5) / (n + 0.5))
    norm = 1 - 0.75 + 0.75 * e["dl"] / idx.avgdl
    expected = idf * (1 * 2.2) / (1 + 1.2 * norm)
    assert e["score"] == pytest.approx(expected)
    assert idx.scores("Speedmatrix")[0] == pytest.approx(expected)


def test_tf_saturates_and_ranks(idx):
    hits = idx.search("Megaspeed", k=10)
    assert hits[0].doc_id == "d3"  # tf=2
    assert {h.doc_id for h in hits} == {"d1", "d3", "d4"}
    assert idx.search("weather nothing")[0].doc_id == "d5"
    assert idx.search("zzzz") == []


def test_save_load_roundtrip(tmp_path, idx):
    idx.save(tmp_path)
    m = BM25.load(root=tmp_path)
    assert m.search("Megaspeed Nvidia") == idx.search("Megaspeed Nvidia")


@pytest.mark.parametrize("stem", [False, True])
def test_matches_bm25s_on_toy(stem):
    m = BM25(stem=stem).fit(list(DOCS), list(DOCS.values()))
    for q in ["Megaspeed Nvidia", "charged Liaw", "Alice Huang police", "H100 Malaysia"]:
        r = compare(m, list(DOCS.values()), q)
        assert r["match"], r
        assert r["max_abs_diff"] < 1e-4
