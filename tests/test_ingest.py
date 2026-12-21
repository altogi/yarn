import pytest

from yarn.ingest import sources as S
from yarn.ingest.chunk import chunk_text, n_tokens
from yarn.ingest.dedupe import fold_syndicated, jaccard, shingles
from yarn.ingest.pipeline import ARTICLES, CHUNKS, TEXT_DIR, pick_date, read_jsonl


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.Example.com/a/b/?utm_source=x&id=3#frag", "https://example.com/a/b?id=3"),
        (
            "https://thehill.com/policy/technology/6224649-x/amp/",
            "https://thehill.com/policy/technology/6224649-x",
        ),
        ("https://www.nst.com.my/amp/business/2026/11/1", "https://nst.com.my/business/2026/11/1"),
        ("https://scmp.com/a/3374742/x?pgtype=topic", "https://scmp.com/a/3374742/x"),
        ("http://site.com/story.amp.html", "https://site.com/story.html"),
    ],
)
def test_canonical_url(url, expected):
    assert S.canonical_url(url) == expected


def test_scmp_www_and_bare_collapse():
    a = S.canonical_url("https://www.scmp.com/tech/x/article/1/y")
    b = S.canonical_url("https://scmp.com/tech/x/article/1/y?pgtype=topic")
    assert a == b


def test_domain_filter():
    allow, block = ["justice.gov", "reuters.com"], ["tech-insider.org"]
    urls = [
        "https://www.justice.gov/opa/pr/x",
        "https://tech-insider.org/a",
        "https://www.reuters.com/x",
        "https://randomblog.net/x",
    ]
    assert S.filter_discovered(urls, allow, block) == [urls[0], urls[2]]


def test_jaccard_and_fold():
    base = " ".join(f"word{i}" for i in range(300))
    copy = base + " extra trailing boilerplate from another station site"
    other = " ".join(f"other{i}" for i in range(300))
    assert jaccard(shingles(base), shingles(copy)) > 0.9
    arts = [
        {"id": "b", "text": copy, "published_at": "2026-12-08"},
        {"id": "a", "text": base, "published_at": "2026-12-07"},
        {"id": "c", "text": other, "published_at": "2026-12-08"},
        {"id": "d", "text": base, "published_at": "2026-12-20"},  # too far apart in time
    ]
    fold_syndicated(arts)
    got = {a["id"]: a["syndicated_from"] for a in arts}
    assert got == {"a": None, "b": "a", "c": None, "d": None}


def test_pick_date():
    assert pick_date("2026-12-08", "2026-12-09") == ("2026-12-08", "seed")
    assert pick_date("2026-11", "2026-11-14") == ("2026-11-14", "page")
    assert pick_date("2026-11", "2025-01-01") == ("2026-11-01", "seed-partial")
    assert pick_date(None, "2025-08-05") == ("2025-08-05", "page")


def _para(n, tag):
    return " ".join(f"{tag}{i}" for i in range(n)) + "."


def test_chunks_offsets_overlap_and_size():
    paras = [_para(120, f"p{k}w") for k in range(8)]
    text = "\n\n".join(paras)
    chunks = chunk_text("a_x", text)
    assert len(chunks) >= 3
    for c in chunks:
        assert text[c.char_start : c.char_end] == c.text
        assert c.n_tokens <= 400
    # one paragraph of overlap between consecutive chunks
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        last_para_of_prev = prev.text.split("\n\n")[-1]
        assert nxt.text.startswith(last_para_of_prev)


def test_long_paragraph_is_split_at_sentences():
    para = " ".join(f"Sentence number {i} has a few words in it." for i in range(120))
    chunks = chunk_text("a_y", para)
    assert len(chunks) > 1
    assert all(c.n_tokens <= 400 for c in chunks)
    for c in chunks:
        assert para[c.char_start : c.char_end] == c.text


def test_n_tokens_keeps_model_names():
    assert n_tokens("H100 and B200 chips") == 4


# --- acceptance checks on the real corpus (skipped before `pin ingest`) -----------------

corpus = pytest.mark.skipif(not ARTICLES.exists(), reason="run `pin ingest` first")


@corpus
def test_corpus_has_60_articles():
    arts = [a for a in read_jsonl(ARTICLES) if not a["paywalled"]]
    assert len(arts) >= 60


@corpus
@pytest.mark.parametrize("group", ["syndication group A", "syndication group B"])
def test_syndication_groups_fold_into_one(group):
    arts = read_jsonl(ARTICLES)
    seeds = [a for a in arts if a.get("note") and group in a["note"]]
    assert len(seeds) >= 4
    # The group's originals: every member is either the original or points at one original.
    roots = {a["syndicated_from"] or a["id"] for a in seeds}
    assert len(roots) == 1, roots


@corpus
def test_every_chunk_maps_back_to_its_text():
    texts = {}
    for c in read_jsonl(CHUNKS):
        t = texts.setdefault(c["article_id"], (TEXT_DIR / f"{c['article_id']}.txt").read_text())
        assert t[c["char_start"] : c["char_end"]] == c["text"]
