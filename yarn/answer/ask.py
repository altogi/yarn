"""Ask mode (§9.6): answer from the graph-aware context, with a citation on every sentence."""

from __future__ import annotations

import hashlib
import json
import re

from yarn import llm
from yarn.answer.context import Context, build_context
from yarn.config import CACHE, settings

ASK_CACHE = CACHE / "ask"
CITE = re.compile(r"\[([CK]\d+)\]")

SYSTEM = """You answer questions about one news story for an investigator: Nvidia chips allegedly
diverted to China through the Singapore firm Megaspeed, the Super Micro export-control criminal case in
New York, and allegations about Alice Huang and Nvidia's Jensen Huang. You answer ONLY from the context
blocks you are given:

- [C..] blocks are passages from news articles and official statements, with outlet and date.
- [K..] blocks are claims from a knowledge graph: subject PREDICATE object, then (status; number of
  independent sources; who it is attributed to; first reported date; disputes or conflicting figures).

Rules:
1. Every sentence ends with at least one citation, using block ids exactly as given: [C3] or [K7] or
   [C3][K7]. That includes the opening summary sentence and any conclusion. Cite the blocks that
   actually support that sentence. Never invent an id. If you can't cite a sentence, leave it out.
   Short bold lead-ins ("**Charges:**") are fine at the start of a cited sentence.
2. Keep the status language and never upgrade it. reported → "X reported"; alleged_by_officials →
   "officials allege" (say which officials); charged → "prosecutors allege / charged"; confirmed_by_party
   → "X confirmed"; admitted → "X admitted"; pleaded_guilty → "pleaded guilty"; convicted. Never state
   an allegation or a charge as fact. A claim's status describes its evidence: "Megaspeed DIVERTED_TO
   China (charged)" means a charging document alleges it, not that Megaspeed is a defendant. Only a
   CHARGED_IN claim makes someone a defendant.
3. Say who says it. When a claim is disputed, give the denial and who made it.
4. When sources give different figures, give each figure with its source. Do not pick one or average.
5. Respect the time frame. "Sources published up to D" means the context already excludes later
   articles: answer as things stood then. "Events up to D" means the question is about what had
   happened by D: later articles may be used for what they report about earlier events, but do not
   describe anything that happened after D. Give dates for time-sensitive statements.
6. If the context does not answer the question, set abstained to true and say plainly what is missing
   (for example "no source reports a sentence"). You may still state, with citations, what the sources
   do say that bears on the question (for example the person's current legal status).
7. Be brief: 2–6 sentences, or a few short bullets for lists or multi-step connections. Markdown is
   allowed (bullets, bold). For "how is X connected to Y", give the chain hop by hop, each hop with
   its status.

Call the record_answer tool once."""

TOOL = {
    "name": "record_answer",
    "description": "Record the cited answer.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer_markdown", "citations", "abstained", "missing"],
        "properties": {
            "answer_markdown": {"type": "string"},
            "citations": {"type": "array", "items": {"type": "string"}},
            "abstained": {"type": "boolean"},
            "missing": {"type": ["string", "null"], "description": "What the sources don't establish."},
        },
    },
}


def prompt_version() -> str:
    return hashlib.sha1((SYSTEM + json.dumps(TOOL, sort_keys=True)).encode()).hexdigest()[:8]


def _call(user: str, phase: str) -> dict:
    system = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    messages = [{"role": "user", "content": user}]
    for _ in range(2):
        msg = llm.create(
            phase,
            "ask",
            model=settings.reason_model,
            max_tokens=4000,
            system=system,
            tools=[TOOL],
            tool_choice={"type": "auto"},
            output_config={"effort": "medium"},
            messages=messages,
        )
        tool = next((b for b in msg.content if b.type == "tool_use"), None)
        if tool is not None:
            return dict(tool.input)
        messages = messages + [
            {
                "role": "assistant",
                "content": [b.model_dump() for b in msg.content if b.type == "text"] or "…",
            },
            {"role": "user", "content": "Please call record_answer now."},
        ]
    return {"answer_markdown": "", "citations": [], "abstained": True, "missing": "model returned no answer"}


def ask(question: str, as_of: str | None = None, phase: str = "phase7") -> dict:
    ctx = build_context(question, as_of)
    when = f"Sources published up to {ctx.as_of}.\n" if ctx.as_of else ""
    when += f"Events up to {ctx.events_by} (the question's cutoff).\n" if ctx.events_by else ""
    when += "\n" if when else ""
    user = f"{when}Context:\n\n{ctx.render()}\n\nQuestion: {question}"
    key = hashlib.sha1(f"{prompt_version()}|{settings.reason_model}|{user}".encode()).hexdigest()
    path = ASK_CACHE / f"{key}.json"
    if path.exists():
        raw = json.loads(path.read_text())
    else:
        raw = _call(user, phase)
        ASK_CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, ensure_ascii=False))
    return finish(ctx, raw)


def finish(ctx: Context, raw: dict) -> dict:
    """Check citations against the context and map cited claims to board elements."""
    blocks = ctx.by_id()
    in_text = CITE.findall(raw["answer_markdown"])
    cited = list(dict.fromkeys(in_text + [c for c in raw["citations"] if c in in_text]))
    unknown = [c for c in cited if c not in blocks]
    cited = [c for c in cited if c in blocks]
    claim_ids = [blocks[c].ref["claim_id"] for c in cited if blocks[c].kind == "claim"]
    edges = [
        blocks[c].ref["edge_id"] for c in cited if blocks[c].kind == "claim" and blocks[c].ref.get("edge_id")
    ]
    return {
        "question": ctx.question,
        "as_of": ctx.as_of,
        "events_by": ctx.events_by,
        "answer_markdown": raw["answer_markdown"],
        "citations": cited,
        "unknown_citations": unknown,
        "used_claim_ids": claim_ids,
        "path": [e for e in dict.fromkeys(edges) if e in ctx.path_edge_ids] or list(dict.fromkeys(edges)),
        "abstained": raw["abstained"],
        "missing": raw.get("missing"),
        "sources": {
            b.id: {"kind": b.kind, **b.ref, "text": b.text if b.kind == "claim" else b.text[:400]}
            for b in ctx.blocks
            if b.id in cited
        },
        "linked": ctx.linked,
        # §10: the subgraph the answer rests on, for the board (cited claims' endpoints and edges)
        "subgraph": {
            "node_ids": sorted(
                {blocks[c].ref[k] for c in cited if blocks[c].kind == "claim" for k in ("subject", "object")}
            ),
            "edge_ids": list(dict.fromkeys(edges)),
        },
    }
