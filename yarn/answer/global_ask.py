"""Global Ask (Phase 10): answer story-wide questions from community summaries, GraphRAG-style.

Local Ask (Chapter 7) retrieves 10 passages and 30 claims around the entities a question names.
"What are the main threads in this story?" names none, so it needs a different route:

  map     one call per community: given its summary and claim lines, rate how much it helps (0-100)
          and list the points it contributes, each with claim ids;
  reduce  one call: the helpful points, highest-rated first, become a cited answer;
  verify  the Chapter 8 verifier checks each sentence against the claims it cites.

Cached by hash, like local Ask. Claim ids are the citations, so chips map straight to threads.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

from yarn import llm
from yarn.config import CACHE, settings

PROMPT_VERSION = "g1"
CACHE_DIR = CACHE / "global_ask"
MIN_RELEVANCE = 20

MAP_SYSTEM = """You help answer a question about a news story (Nvidia chips allegedly diverted to China
via Megaspeed, the Super Micro export case, the Alice Huang intelligence allegations). You see ONE
cluster of the story: its summary and its claim lines, each with an id like cl_1a2b3c4d5e6f and a
status. Call record_points with:
- relevance: 0-100, how much this cluster helps answer the question (0 = not at all);
- points: up to 5 short points this cluster contributes to the answer, each with the claim ids that
  support it (copied exactly) and the status words those claims carry. No points if relevance is 0."""

REDUCE_SYSTEM = """You answer a question about a news story from points contributed by clusters of
the story's knowledge graph. Each point carries claim ids in square brackets and a relevance score.
Call record_answer with answer_markdown:
- Start with one sentence that answers the question directly, then the details (bullets are fine).
- EVERY sentence ends with one or more claim ids from the points, in square brackets, exactly as given,
  e.g. [cl_1a2b3c4d5e6f]. Never invent ids.
- Keep status language: "reported", "officials allege", "prosecutors charge/allege", "confirmed",
  "admitted", "pleaded guilty". Never state an allegation or a charge as fact. Mention disputes and
  conflicting figures. Prefer high-relevance points; leave out what doesn't answer the question.
- 150-350 words. If the points can't answer the question, set abstained and say what is missing."""

MAP_TOOL = {
    "name": "record_points",
    "description": "This cluster's relevance to the question and the points it contributes.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["relevance", "points"],
        "properties": {
            "relevance": {"type": "integer"},
            "points": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["point", "claim_ids"],
                    "properties": {
                        "point": {"type": "string"},
                        "claim_ids": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        },
    },
}

REDUCE_TOOL = {
    "name": "record_answer",
    "description": "The final cited answer.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer_markdown", "abstained"],
        "properties": {"answer_markdown": {"type": "string"}, "abstained": {"type": "boolean"}},
    },
}


def _cached_call(purpose: str, system: str, tool: dict, user: str, max_tokens: int) -> dict:
    key = hashlib.sha1(f"{PROMPT_VERSION}|{settings.reason_model}|{system}|{user}".encode()).hexdigest()
    path = CACHE_DIR / f"{purpose}_{key}.json"
    if path.exists():
        return json.loads(path.read_text())
    msg = llm.create(
        "phase10",
        purpose,
        model=settings.reason_model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        tools=[tool],
        tool_choice={"type": "auto"},
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": user}],
    )
    t = next((b for b in msg.content if b.type == "tool_use"), None)
    if t is None:
        raise RuntimeError(f"{purpose}: the model did not call {tool['name']}")
    out = dict(t.input)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False))
    return out


def map_community(question: str, c: dict, lines: dict[str, str]) -> dict:
    body = "\n".join(f"{cid}: {lines[cid]}" for cid in c["claim_ids"])
    user = f"Question: {question}\n\nCluster: {c['title']}\nSummary: {c['summary']}\n\nClaims:\n{body}"
    out = _cached_call("global_map", MAP_SYSTEM, MAP_TOOL, user, 2000)
    valid = set(c["claim_ids"])
    points = [
        {"point": p["point"], "claim_ids": [i for i in p["claim_ids"] if i in valid]}
        for p in out["points"]
        if any(i in valid for i in p["claim_ids"])
    ]
    return {"community": c["id"], "title": c["title"], "relevance": out["relevance"], "points": points}


def run_global(question: str) -> dict:
    from yarn.agent.loop import ID, Run, _prune, cited_sentences, normalise_cites, verify
    from yarn.answer.context import claim_line
    from yarn.api.store import store
    from yarn.graph.claims import yarn_id
    from yarn.graph.communities import load

    data = load()
    if not data:
        raise RuntimeError("no communities: run `pin communities` first")
    st = store()
    claims, _ = st.snapshot(None)
    names = {e: v["canonical_name"] for e, v in st.entities.items()}
    lines = {c["id"]: claim_line(c, names) for c in claims}
    edge_of = {c["id"]: yarn_id(c["subject"], c["predicate"], c["object"]) for c in claims}

    with ThreadPoolExecutor(4) as ex:
        maps = list(ex.map(lambda c: map_community(question, c, lines), data["communities"]))
    used = sorted(
        (m for m in maps if m["relevance"] >= MIN_RELEVANCE and m["points"]), key=lambda m: -m["relevance"]
    )

    if not used:
        return {
            "question": question,
            "scope": "global",
            "abstained": True,
            "answer_markdown": "",
            "maps": maps,
        }
    points = "\n\n".join(
        f"Cluster '{m['title']}' (relevance {m['relevance']}):\n"
        + "\n".join(f"- {p['point']} [{']['.join(p['claim_ids'])}]" for p in m["points"])
        for m in used
    )
    red = _cached_call(
        "global_reduce", REDUCE_SYSTEM, REDUCE_TOOL, f"Question: {question}\n\nPoints:\n{points}", 3000
    )
    md = normalise_cites(red["answer_markdown"])
    allowed = {i for m in used for p in m["points"] for i in p["claim_ids"]}
    cited = sorted(set(ID.findall(md)))
    run = Run()
    v = verify(run, {"answer_markdown": md}, phase="phase10")
    if not v["passed"]:  # as in Chapter 8: unsupported sentences are removed, and the answer says so
        md = _prune(md, v["dropped"])
        cited = sorted(set(ID.findall(md)))
    sents = cited_sentences(md)
    return {
        "question": question,
        "scope": "global",
        "abstained": red["abstained"],
        "answer_markdown": md,
        "citations": cited,
        "unknown_citations": [i for i in cited if i not in allowed],
        "coverage": round(sum(bool(ids) for _, ids, _ in sents) / max(1, len(sents)), 3),
        "verification": {k: v[k] for k in ("passed", "support_rate", "dropped")},
        "communities": [{k: m[k] for k in ("community", "title", "relevance")} for m in maps],
        "used_communities": [m["community"] for m in used],
        "subgraph": {
            "node_ids": sorted(
                {
                    e
                    for c in data["communities"]
                    if c["id"] in {m["community"] for m in used}
                    for e in c["entities"]
                }
            ),
            "edge_ids": sorted({edge_of[i] for i in cited if i in edge_of}),
        },
        "llm_calls": len(maps) + 1 + run.calls,
    }
