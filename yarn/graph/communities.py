"""Communities and their summaries (PROJECT_YARN.md §14, Phase 10): a small GraphRAG.

1. Build an undirected, weighted entity graph from the YARN edges (one edge per entity pair; weight
   1 + log2(1 + sources) summed over the pair's threads, so well-sourced threads pull harder).
2. Leiden (modularity, fixed seed) splits it into communities.
3. One LLM call per community writes a title and a short cited summary from the community's own
   claim lines. Communities of two entities are summarised together as "smaller threads".
4. Everything lands in PROCESSED/communities.json; summaries are cached by content hash.

`pin communities` runs it. The API and global Ask only read the JSON.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from yarn import llm
from yarn.config import CACHE, PROCESSED, settings

OUT = PROCESSED / "communities.json"
SUMMARY_CACHE = CACHE / "communities"
SEED = 42
MIN_SIZE = 3  # smaller communities are pooled into one "smaller threads" summary
PROMPT_VERSION = "c1"

SYSTEM = """You write one section of an analyst's map of a news story: a summary of one cluster of
related entities and the sourced claims between them. You get the cluster's entities and its claim
lines; each line has an id like cl_1a2b3c4d5e6f, a status (reported < alleged_by_officials < charged <
confirmed_by_party < admitted < pleaded_guilty < convicted), its sources and any disputes.

Call record_community with:
- title: 3-8 words naming what this cluster is about (e.g. "The Super Micro export case").
- summary_markdown: 3-6 sentences. Every sentence ends with one or more claim ids in square brackets,
  copied exactly, e.g. [cl_1a2b3c4d5e6f]. Keep the status language: "reported", "officials allege",
  "prosecutors charge/allege", "confirmed", "admitted", "pleaded guilty". Never state an allegation or a
  charge as fact. Mention denials and conflicting figures when the lines show them.
- key_entities: the 3-6 most central entity names, as written in the entity list."""

TOOL = {
    "name": "record_community",
    "description": "Record the cluster's title, cited summary and central entities.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "summary_markdown", "key_entities"],
        "properties": {
            "title": {"type": "string"},
            "summary_markdown": {"type": "string"},
            "key_entities": {"type": "array", "items": {"type": "string"}},
        },
    },
}


def entity_graph(yarn: list[dict]):
    """igraph Graph over the entities that have YARN edges; returns (graph, entity ids by vertex)."""
    import igraph as ig

    ids = sorted({y["subject"] for y in yarn} | {y["object"] for y in yarn})
    ix = {e: i for i, e in enumerate(ids)}
    weight: Counter = Counter()
    for y in yarn:
        a, b = sorted((ix[y["subject"]], ix[y["object"]]))
        weight[(a, b)] += 1 + math.log2(1 + y["n_sources"])
    g = ig.Graph(n=len(ids), edges=list(weight), edge_attrs={"weight": list(weight.values())})
    return g, ids


def detect(
    yarn: list[dict], seed: int = SEED, resolution: float | None = None
) -> tuple[list[list[str]], float]:
    """Leiden communities as lists of entity ids, largest first, and the partition's modularity.
    resolution=None optimises plain modularity; a number uses RB-configuration with that resolution."""
    import leidenalg as la

    g, ids = entity_graph(yarn)
    if resolution is None:
        p = la.find_partition(g, la.ModularityVertexPartition, weights="weight", seed=seed)
    else:
        p = la.find_partition(
            g, la.RBConfigurationVertexPartition, weights="weight", resolution_parameter=resolution, seed=seed
        )
    comms = sorted(([ids[v] for v in c] for c in p), key=lambda c: (-len(c), c))
    return comms, g.modularity(p.membership, weights="weight")


def stability(yarn: list[dict], seeds=range(10)) -> dict:
    """How much the partition depends on the random seed: NMI of each seed's partition vs seed 42."""
    import igraph as ig

    ref, _ = detect(yarn, SEED)
    ids = sorted({e for c in ref for e in c})

    def membership(comms):
        m = {e: k for k, c in enumerate(comms) for e in c}
        return [m[e] for e in ids]

    nmis, counts = [], []
    for s in seeds:
        comms, _ = detect(yarn, s)
        counts.append(len(comms))
        nmis.append(ig.compare_communities(membership(ref), membership(comms), method="nmi"))
    return {
        "seeds": len(nmis),
        "nmi_min": round(min(nmis), 3),
        "nmi_mean": round(sum(nmis) / len(nmis), 3),
        "n_communities": sorted(set(counts)),
    }


def _summarise(entities: list[str], lines: list[str], names: dict[str, str]) -> dict:
    user = "Entities:\n" + "\n".join(f"- {names[e]}" for e in entities) + "\n\nClaims:\n" + "\n".join(lines)
    key = hashlib.sha1(f"{PROMPT_VERSION}|{settings.reason_model}|{SYSTEM}|{user}".encode()).hexdigest()
    path = SUMMARY_CACHE / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text())
    msg = llm.create(
        "phase10",
        "community_summary",
        model=settings.reason_model,
        max_tokens=2500,
        system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        tools=[TOOL],
        tool_choice={"type": "auto"},
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": user}],
    )
    tool = next((b for b in msg.content if b.type == "tool_use"), None)
    if tool is None:
        raise RuntimeError("community summary: no record_community call")
    out = dict(tool.input)
    SUMMARY_CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False))
    return out


def build(log=print) -> dict:
    """Detect communities on the full (as_of=None) graph, summarise them, write communities.json."""
    from yarn.answer.context import claim_line
    from yarn.api.store import store

    st = store()
    claims, yarn = st.snapshot(None)
    names = {e: v["canonical_name"] for e, v in st.entities.items()}
    by_id = {c["id"]: c for c in claims}
    comms, modularity = detect(yarn)
    member = {e: k for k, c in enumerate(comms) for e in c}

    groups: list[dict] = []
    small: list[str] = []
    for c in comms:
        if len(c) >= MIN_SIZE:
            groups.append({"entities": c})
        else:
            small += c
    if small:
        groups.append({"entities": small, "pooled": True})
    gid = {e: k for k, g in enumerate(groups) for e in g["entities"]}

    for k, g in enumerate(groups):
        inside = [y for y in yarn if gid.get(y["subject"]) == k and gid.get(y["object"]) == k]
        # pooled small communities: keep only edges inside each original community
        if g.get("pooled"):
            inside = [y for y in inside if member[y["subject"]] == member[y["object"]]]
        cids = sorted({cid for y in inside for cid in y["claim_ids"] if by_id[cid]["status"]})
        g.update(
            id=f"c{k}",
            edge_ids=sorted(y["id"] for y in inside),
            claim_ids=cids,
            n_sources=len({e["outlet"] for cid in cids for e in by_id[cid]["support"]}),
            lines=[f"{cid}: {claim_line(by_id[cid], names)}" for cid in cids],
        )

    with ThreadPoolExecutor(4) as ex:
        sums = list(ex.map(lambda g: _summarise(g["entities"], g["lines"], names), groups))

    out_groups = []
    for g, s in zip(groups, sums, strict=True):
        cross = Counter()
        for y in yarn:
            a, b = gid.get(y["subject"]), gid.get(y["object"])
            if a != b and int(g["id"][1:]) in (a, b):
                cross[f"c{b if a == int(g['id'][1:]) else a}"] += 1
        out_groups.append(
            {
                "id": g["id"],
                "title": s["title"] if not g.get("pooled") else f"Smaller threads: {s['title']}",
                "summary": s["summary_markdown"],
                "key_entities": s["key_entities"],
                "entities": g["entities"],
                "edge_ids": g["edge_ids"],
                "claim_ids": g["claim_ids"],
                "n_sources": g["n_sources"],
                "pooled": bool(g.get("pooled")),
                "links": dict(cross.most_common()),  # threads that cross to other communities
            }
        )
        log(
            f"  {g['id']} ({len(g['entities'])} entities, {len(g['claim_ids'])} claims): "
            + out_groups[-1]["title"]
        )
    result = {
        "algorithm": "leiden/modularity",
        "seed": SEED,
        "modularity": round(modularity, 3),
        "n_raw_communities": len(comms),
        "stability": stability(yarn),
        "communities": out_groups,
    }
    OUT.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return {k: v for k, v in result.items() if k != "communities"} | {"summarised": len(out_groups)}


def load() -> dict | None:
    return json.loads(OUT.read_text()) if OUT.exists() else None


def colour_map(data: dict | None = None) -> dict[str, str]:
    """entity id -> community id, for the board."""
    data = data or load() or {"communities": []}
    out: dict[str, str] = defaultdict(str)
    for c in data["communities"]:
        for e in c["entities"]:
            out[e] = c["id"]
    return dict(out)
