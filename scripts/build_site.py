"""Build site/: a static, read-only snapshot of Project Yarn for GitHub Pages.

    uv run python scripts/build_site.py            # data + web app -> site/
    uv run python scripts/build_site.py --record   # also re-record the Investigate runs (about $0.20 each)

GitHub Pages serves files only: no Neo4j, no Python, no LLM. So everything the web app would ask the API
is computed here once and written as JSON under site/data/, and the app is built with VITE_STATIC=1 so
that web/src/api.ts reads those files instead:

- graph: one file per date on which the board changes (the timeline picks the latest one at or before it)
- articles, entities, edge evidence, communities: one file each
- search: a BM25 index and the chunk embeddings, so keyword, semantic and hybrid search run in the browser
- ask / global / investigate: recorded responses for the example queries in EXAMPLES

Copyright (§5): article full text stays local. Only US federal works (justice.gov, 17 U.S.C. §105) keep
their text; for everything else the site carries the short quoted sentences behind each claim, a
300-character snippet per passage, the outlet, the date and a link to the original.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
DATA = SITE / "data"
RECORDED = ROOT / "eval" / "results" / "site_investigate.json"  # agent runs cost money: keep them
PUBLIC_DOMAIN_HOSTS = ("justice.gov",)
EXCERPT = 300  # characters of a passage shown for a copyrighted source

SEARCH_MODES = ["bm25", "dense", "graph"]
EXAMPLES = {
    "search": [
        "Speedmatrix re-export investigation",
        "Shuwei Shao superseding indictment",
        "Operation Gatekeeper Nvidia GPUs seized",
        "Megaspeed post-shipment verification June 2025",
        "Which Southeast Asian trade ministry is checking whether imported AI chips were shipped onward?",
        "who helped move the servers?",
    ],
    "ask": [
        "What links the Super Micro indictment to Alice Huang?",
        "How is Jensen Huang connected to Sam Shao?",
        "Which defendants in the SDNY case have ties to Super Micro?",
        "Through which countries did Megaspeed's chips reportedly pass?",
        "How much Nvidia hardware did Megaspeed buy?",
        "Did Nvidia knowingly ship restricted chips to China via Megaspeed?",
        "What sentence did Wally Liaw receive?",
    ],
    "global": [
        "What are the main threads?",
        "Which governments are involved, and what is each doing?",
        "What is disputed in this story?",
    ],
    "investigate": [
        "Build a who's-who of everyone charged in the SDNY case, with roles and statuses.",
        "Map every documented route by which Nvidia hardware allegedly reached Chinese customers via "
        "Megaspeed, and rate each by evidence status.",
    ],
}


def write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str))


def public_domain(article: dict) -> bool:
    host = urlparse(article.get("url") or "").netloc.removeprefix("www.")
    return host.endswith(PUBLIC_DOMAIN_HOSTS) and not article.get("paywalled")


def clip(text: str) -> str:
    return text if len(text) <= EXCERPT else text[:EXCERPT].rsplit(" ", 1)[0] + " …"


def export_data(record: bool) -> dict:
    from yarn.api.store import store

    st = store()
    if DATA.exists():
        shutil.rmtree(DATA)
    stats: dict = {}

    # --- graph snapshots: the board changes only on days when something was published
    dates = sorted({(a.get("published_at") or "")[:10] for a in st.articles.values()} - {""})
    index, last = [], None
    for d in dates:
        g = st.graph(d)
        body = json.dumps({"nodes": g["nodes"], "edges": g["edges"]}, sort_keys=True)
        if body != last and g["edges"]:
            write(DATA / "graph" / f"{d}.json", g)
            index.append(d)
            last = body
    latest = st.graph(None)
    write(DATA / "graph" / "latest.json", latest)
    write(DATA / "graph" / "index.json", index)
    stats["graph_snapshots"] = len(index)

    # --- articles (full text only for public-domain documents)
    write(DATA / "articles.json", st.article_list())
    pd_ids = set()
    for aid, a in st.articles.items():
        keep = public_domain(a)
        if keep:
            pd_ids.add(aid)
        detail = st.article(aid, with_text=True) if keep else st.article(aid, with_text=False)
        if detail:
            if not keep:
                detail["text"] = None
            write(DATA / "articles" / f"{aid}.json", detail)
    stats["articles"], stats["articles_with_text"] = len(st.articles), len(pd_ids)

    # --- entities and edge evidence, for everything on the full board
    for n in latest["nodes"]:
        write(DATA / "entities" / f"{n['id']}.json", st.entity(n["id"]))
    for e in latest["edges"]:
        write(DATA / "edges" / f"{e['id']}.json", st.evidence(e["id"]))
    stats["entities"], stats["edges"] = len(latest["nodes"]), len(latest["edges"])

    from yarn.graph.communities import load

    write(DATA / "communities.json", load() or {"modularity": 0, "communities": []})

    examples: dict = {m: EXAMPLES["search"] for m in SEARCH_MODES}

    # --- search runs in the browser (web/src/localSearch.ts): ship the indexes, not the text.
    # BM25 needs term counts per chunk and semantic search needs one vector per chunk; neither lets a
    # reader rebuild an article. Each hit shows the same 300-character snippet the API returns.
    import numpy as np

    from yarn.retrieval.bm25 import BM25
    from yarn.retrieval.dense import chunk_embeddings

    chunks = [c for c in st.chunks.values() if c["article_id"] in st.articles]
    ids = [c["id"] for c in chunks]
    bm = BM25().fit(ids, [c["text"] for c in chunks])
    write(
        DATA / "search" / "bm25.json",
        {
            "k1": bm.k1,
            "b": bm.b,
            "avgdl": bm.avgdl,
            "doc_len": [int(n) for n in bm.doc_len],
            "postings": {t: [d.tolist(), [int(f) for f in tf]] for t, (d, tf) in bm.postings.items()},
        },
    )
    meta = []
    for c in chunks:
        a = st.articles[c["article_id"]]
        meta.append(
            {
                "chunk_id": c["id"],
                "article_id": c["article_id"],
                "outlet": a.get("outlet"),
                "published_at": a.get("published_at"),
                "title": a.get("title"),
                "snippet": c["text"][:EXCERPT],
                "entity_ids": sorted(st.chunk_entities.get(c["id"], ())),
                "claim_ids": sorted(st.chunk_claims.get(c["id"], ())),
            }
        )
    write(DATA / "search" / "chunks.json", meta)
    emb = chunk_embeddings(chunks)
    (DATA / "search" / "embeddings.bin").write_bytes(np.stack([emb[i] for i in ids]).astype("<f4").tobytes())
    stats["chunks"] = len(chunks)

    # --- ask (cached by prompt hash, so this costs nothing once answered)
    from yarn.answer.ask import ask

    for i, q in enumerate(EXAMPLES["ask"]):
        r = ask(q, None)
        for s in r["sources"].values():  # a passage block carries the whole chunk: publish an excerpt
            if s.get("kind") == "chunk" and s.get("article_id") not in pd_ids:
                s["text"] = clip(s["text"])
        write(DATA / "ask" / f"{i}.json", r)
    examples["ask"] = EXAMPLES["ask"]

    from yarn.answer.global_ask import run_global

    for i, q in enumerate(EXAMPLES["global"]):
        write(DATA / "global" / f"{i}.json", run_global(q))
    examples["global"] = EXAMPLES["global"]

    # --- investigate: replayed from a recording
    runs = json.loads(RECORDED.read_text()) if RECORDED.exists() else {}
    for q in EXAMPLES["investigate"]:
        if q not in runs or record:
            from yarn.agent.loop import investigate

            print(f"recording agent run: {q[:60]}…", flush=True)
            runs[q] = list(investigate(q))
            RECORDED.write_text(json.dumps(runs, ensure_ascii=False, indent=1, default=str))
    for i, q in enumerate(EXAMPLES["investigate"]):
        write(DATA / "investigate" / f"{i}.json", runs[q])
    examples["investigate"] = EXAMPLES["investigate"]

    write(DATA / "examples.json", examples)

    from yarn.evaluation.report import build_report

    write(DATA / "eval.json", build_report())
    return stats


def build_web() -> None:
    env = {**os.environ, "VITE_STATIC": "1"}
    out = ROOT / "web" / "dist-static"
    subprocess.run(
        ["npx", "vite", "build", "--base", "./", "--outDir", str(out), "--emptyOutDir"],
        cwd=ROOT / "web",
        env=env,
        check=True,
    )
    shutil.rmtree(SITE / "assets", ignore_errors=True)  # hashed file names: drop the previous build's
    shutil.copytree(out, SITE, dirs_exist_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="re-record the Investigate runs (LLM cost)")
    args = ap.parse_args()
    SITE.mkdir(exist_ok=True)
    stats = export_data(args.record)
    build_web()
    (SITE / ".nojekyll").write_text("")
    size = sum(f.stat().st_size for f in SITE.rglob("*") if f.is_file()) / 1e6
    print(f"site/: {stats}, {size:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
