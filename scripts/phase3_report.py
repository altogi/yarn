"""Phase 3 numbers for Chapter 3: claims, rejections, usage, and the running question."""

import json
from collections import Counter

from yarn.config import PROCESSED
from yarn.extract.run import EXTRACTIONS, REJECTED
from yarn.ingest.pipeline import read_jsonl
from yarn.llm import USAGE_LOG

PRICE = {"claude-sonnet-5-5": {"in": 2.0, "out": 10.0, "cache_read": 0.10, "cache_write": 2.5}}

rows = read_jsonl(EXTRACTIONS)
rej = read_jsonl(REJECTED)
claims = [dict(c, chunk_id=r["chunk_id"], outlet=r["outlet"]) for r in rows for c in r["claims"]]
ents = [e for r in rows for e in r["entities"]]
out = {
    "chunks": len(rows),
    "chunks_with_claims": sum(1 for r in rows if r["claims"]),
    "failed_chunks": Counter(r["stop_reason"] for r in rows if r["stop_reason"] != "tool_use"),
    "entity_mentions": len(ents),
    "entity_types": Counter(e["type"] for e in ents),
    "distinct_surfaces": len({e["surface"] for e in ents}),
    "claims_kept": len(claims),
    "claims_rejected": len(rej),
    "reject_rate": round(len(rej) / max(1, len(rej) + len(claims)), 3),
    "rejected_by_reason": Counter(r["reason"] for r in rej),
    "by_predicate": Counter(c["predicate"] for c in claims),
    "by_status": Counter(c["status"] for c in claims),
    "denials": sum(1 for c in claims if c["polarity"] == "denies"),
    "with_value": sum(1 for c in claims if c["value"]),
}
usage = [json.loads(line) for line in open(USAGE_LOG)]
u = {}
for r in usage:
    if r["phase"] != "phase3":
        continue
    k = r["purpose"]
    d = u.setdefault(k, Counter())
    if r.get("timeout"):
        d["timeouts"] += 1
        continue
    d["calls"] += 1
    for f in ("input", "output", "cache_read", "cache_write"):
        d[f] += r[f]
    p = PRICE[r["model"]]
    d["usd"] += (
        r["input"] * p["in"]
        + r["output"] * p["out"]
        + r["cache_read"] * p["cache_read"]
        + r["cache_write"] * p["cache_write"]
    ) / 1e6
out["usage"] = {k: {kk: round(vv, 2) for kk, vv in v.items()} for k, v in u.items()}

print(json.dumps(out, indent=1, default=dict))
print("\n--- rejection examples ---")
seen = set()
for r in rej:
    if r["reason"] in seen:
        continue
    seen.add(r["reason"])
    c = r["claim"]
    print(f"[{r['reason']}] {c['subject']} {c['predicate']} {c['object']} ({c['status']})")
    print(f"   quote: {c['quote'][:160]!r}")
print("\n--- running question: claims touching Alice Huang, Megaspeed, Shao, Super Micro ---")
keys = ("alice", "megaspeed", "shao", "super micro", "supermicro")
for c in claims:
    s = (c["subject"] + " " + c["object"]).lower()
    if sum(k in s for k in keys) >= 2 or ("alice" in s and c["predicate"] != "INVESTIGATED_BY"):
        print(
            f"{c['subject']} -{c['predicate']}-> {c['object']} [{c['status']}, {c['polarity']}]"
            f" {c['outlet']}: {c['quote'][:110]!r}"
        )
(PROCESSED / "phase3_report.json").write_text(json.dumps(out, indent=1, default=dict))
