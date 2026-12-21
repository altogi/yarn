"""Phase 2 acceptance and chapter numbers: bm25s parity, a hand breakdown, variants, Lucene."""

import json
import time

import numpy as np

from yarn.config import PROCESSED
from yarn.graph.load_corpus import fulltext_search
from yarn.retrieval.oracle import compare
from yarn.retrieval.search import bm25_index, chunks_by_id

QUERIES = [
    "What links the Super Micro indictment to Alice Huang?",
    "Speedmatrix re-export investigation",
    "Shuwei Shao superseding indictment",
    "Megaspeed post-shipment verification June 2025",
    "Operation Gatekeeper Nvidia GPUs seized",
    "ALX Solutions H100 exports",
    "Huang Le",
    "Nvidia board reinstates Huang",
    "Singapore Ministry of Home Affairs statement",
    "hair dryer serial number labels dummy servers",
]


def main():
    chunks = list(chunks_by_id().values())
    texts = [c["text"] for c in chunks]
    out = {"n_chunks": len(chunks), "parity": {}, "variants": {}, "fulltext_overlap": {}}
    for stem in (False, True):
        m = bm25_index(stem)
        rows = [compare(m, texts, q) for q in QUERIES]
        out["parity"][m.name] = {
            "matched": sum(r["match"] for r in rows),
            "of": len(rows),
            "max_abs_diff": max(r["max_abs_diff"] for r in rows),
        }
        for r in rows:
            print(f"[{m.name}] match={r['match']} diff={r['max_abs_diff']:.2e}  {r['query']}")

    plain, stem = bm25_index(False), bm25_index(True)
    for q in QUERIES:
        a = [h.doc_id for h in plain.search(q, 10)]
        b = [h.doc_id for h in stem.search(q, 10)]
        t0 = time.perf_counter()
        ft = [cid for cid, _ in fulltext_search(q, 10)]
        ft_ms = (time.perf_counter() - t0) * 1000
        out["variants"][q] = {
            "overlap_stem_vs_plain@10": len(set(a) & set(b)),
            "plain_terms": plain.query_terms(q),
            "stem_terms": stem.query_terms(q),
        }
        out["fulltext_overlap"][q] = {"overlap@10": len(set(a) & set(ft)), "fulltext_ms": round(ft_ms, 1)}
        print(f"{q[:50]:<50} stem∩plain={len(set(a) & set(b)):>2} lucene∩plain={len(set(a) & set(ft)):>2}")

    # Latency of our BM25
    t0 = time.perf_counter()
    for _ in range(20):
        for q in QUERIES:
            plain.search(q, 10)
    out["bm25_ms_per_query"] = round((time.perf_counter() - t0) * 1000 / (20 * len(QUERIES)), 3)

    # Hand breakdown for the running question's top hit
    q = QUERIES[0]
    top = plain.search(q, 1)[0]
    out["explain"] = plain.explain(q, top.doc_id)
    out["explain"]["text"] = chunks_by_id()[top.doc_id]["text"][:600]
    out["index_stats"] = {
        "N": plain.N,
        "avgdl": plain.avgdl,
        "terms": len(plain.postings),
        "terms_stem": len(stem.postings),
        "dl_p50": float(np.median(plain.doc_len)),
    }
    (PROCESSED / "phase2_report.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out["parity"], indent=1), out["bm25_ms_per_query"], "ms/query")


if __name__ == "__main__":
    main()
