"""Phase 4 numbers for Chapter 4: resolution decisions, graph shape, the running question."""

import json
from collections import Counter

from yarn.graph.claims import CLAIMS, YARN
from yarn.graph.db import driver
from yarn.ingest.pipeline import read_jsonl
from yarn.resolve.resolve import ENTITIES, LOG

ents = read_jsonl(ENTITIES)
log = read_jsonl(LOG)
cl = read_jsonl(CLAIMS)
y = read_jsonl(YARN)
out = {
    "resolution_decisions": Counter(f"{r['stage']}:{r['decision']}" for r in log),
    "entities": len(ents),
    "entity_types": Counter(e["type"] for e in ents),
    "generic_bodies": sum(e["generic"] for e in ents),
    "placeholders": [e["canonical_name"] for e in ents if e["placeholder"]],
    "claims": len(cl),
    "denial_only_claims": sum(1 for c in cl if not c["support"]),
    "disputed_claims": sum(c["disputed"] for c in cl),
    "value_conflicts": sum(c["value_conflict"] for c in cl),
    "supported_by": sum(len(c["support"]) for c in cl),
    "disputed_by": sum(len(c["dispute"]) for c in cl),
    "single_source_claims": sum(1 for c in cl if c["n_sources"] == 1),
    "yarn_edges": len(y),
    "yarn_status": Counter(x["status"] for x in y),
    "yarn_n_sources": Counter(min(x["n_sources"], 5) for x in y),
    "yarn_disputed": sum(x["disputed"] for x in y),
}
print(json.dumps(out, indent=1, default=dict))
Q = """
MATCH p = allShortestPaths((a:Organization {canonical_name: 'Super Micro Computer'})-[:YARN*..5]-
                           (b:Person {canonical_name: 'Alice Huang'}))
RETURN [r IN relationships(p) | startNode(r).canonical_name + ' -' + r.predicate + '-> ' +
        endNode(r).canonical_name + ' (' + r.status + ', ' + toString(r.n_sources) + ')'] AS hops
"""
with driver().session() as s:
    print("\nshortest Super Micro <-> Alice Huang:")
    for r in s.run(Q):
        print("  " + "\n  ".join(r["hops"]))
