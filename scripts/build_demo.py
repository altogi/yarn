"""Build demo/: the committed, public-domain slice of the corpus (PROJECT_YARN.md §11, Phase 9).

Only works of the US federal government (17 U.S.C. §105) go in: the justice.gov releases. Their full
text, chunks, extractions and entity mentions are copied from data/; everything downstream (claims,
YARN edges, BM25, embeddings, Neo4j) is rebuilt by the pipeline with `YARN_DATA=demo uv run pin load`.
No LLM call is needed: extraction and resolution results are reused, not recomputed.
"""

from __future__ import annotations

import json
import shutil
from urllib.parse import urlparse

from yarn.config import ROOT

SRC, DST = ROOT / "data", ROOT / "demo"
PUBLIC_DOMAIN_HOSTS = ("justice.gov",)  # US federal works only; Singapore/Malaysia government pages are not


def read(path):
    return [json.loads(line) for line in open(path)]


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def main() -> None:
    arts = [
        a
        for a in read(SRC / "processed/articles.jsonl")
        if urlparse(a.get("url") or "").netloc.removeprefix("www.").endswith(PUBLIC_DOMAIN_HOSTS)
        and not a.get("paywalled")
    ]
    ids = {a["id"] for a in arts}
    chunks = [c for c in read(SRC / "processed/chunks.jsonl") if c["article_id"] in ids]
    cids = {c["id"] for c in chunks}
    extractions = [r for r in read(SRC / "processed/extractions.jsonl") if r["chunk_id"] in cids]
    mentions = [m for m in read(SRC / "processed/mentions.jsonl") if m["chunk_id"] in cids]
    eids = {m["entity_id"] for m in mentions if m.get("entity_id")}
    entities = [e for e in read(SRC / "processed/entities.jsonl") if e["id"] in eids]

    if DST.exists():
        shutil.rmtree(DST)
    for a in arts:
        (DST / "raw/text").mkdir(parents=True, exist_ok=True)
        shutil.copy(SRC / "raw/text" / f"{a['id']}.txt", DST / "raw/text" / f"{a['id']}.txt")
    for name, rows in (
        ("articles", arts),
        ("chunks", chunks),
        ("extractions", extractions),
        ("mentions", mentions),
        ("entities", entities),
    ):
        write(DST / "processed" / f"{name}.jsonl", rows)
    (DST / ".gitignore").write_text(  # rebuilt by `pin load`, never committed
        "cache/\nprocessed/bm25/\nprocessed/claims.jsonl\nprocessed/yarn.jsonl\n"
        "processed/dropped_after_resolution.jsonl\nprocessed/llm_usage.jsonl\n"
    )
    (DST / "README.md").write_text(
        "# Demo corpus\n\nPublic-domain US government documents (17 U.S.C. §105) from the full corpus, "
        "built by `scripts/build_demo.py`.\nArticles: "
        + ", ".join(f"{a['outlet']} {a['published_at']} “{a['title']}”" for a in arts)
        + f".\n\n{len(chunks)} chunks, {sum(len(r['claims']) for r in extractions)} extracted claims, "
        f"{len(entities)} entities. Load with `YARN_DATA=demo uv run pin load`.\n"
    )
    print(f"demo: {len(arts)} articles, {len(chunks)} chunks, {len(entities)} entities")


if __name__ == "__main__":
    main()
