"""Build the answering context (§9.6): retrieved chunks [C..] and graph claims [K..].

[C3] <chunk text> (Al Jazeera, 2026-12-08)
[K7] Shuwei Shao ACTED_FOR Megaspeed International (charged; 5 sources)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from yarn.api.store import store
from yarn.extract.schema import STATUS_RANK

MAX_CHUNKS = 10
MAX_CLAIMS = 30
MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        1,
    )
}
BEFORE = re.compile(r"\bbefore\s+(?:(\d{1,2})\s+([a-z]+),?\s+(\d{4})|([a-z]+)\s+(\d{1,2}),?\s+(\d{4}))", re.I)


@dataclass
class Block:
    id: str  # "C3" or "K7"
    kind: str  # "chunk" or "claim"
    text: str  # what the model sees
    ref: dict = field(default_factory=dict)  # chunk_id/article_id/offsets, or claim_id/edge_id


@dataclass
class Context:
    question: str
    as_of: str | None  # publication cutoff (the board's timeline): only sources published by then
    blocks: list[Block]
    linked: dict[str, str]
    paths: list[dict]
    path_edge_ids: set[str]
    events_by: str | None = None  # event cutoff from the question ("before 23 November" -> 2026-11-22)

    def render(self) -> str:
        return "\n\n".join(f"[{b.id}] {b.text}" for b in self.blocks)

    def by_id(self) -> dict[str, Block]:
        return {b.id: b for b in self.blocks}


def as_of_from_question(q: str) -> str | None:
    """'before 23 November 2026' -> '2026-11-22'. The timeline slider can also pass as_of."""
    m = BEFORE.search(q)
    if not m:
        return None
    d, mon, y = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(5), m.group(4), m.group(6))
    if mon.lower() not in MONTHS:
        return None
    return (date(int(y), MONTHS[mon.lower()], int(d)) - timedelta(days=1)).isoformat()


def claim_line(cl: dict, names: dict[str, str]) -> str:
    """One claim as a sentence-like line, with its status, sources, attribution and disputes."""
    q = f" [{cl['qualifier']}]" if cl.get("qualifier") else ""
    v = f" — value: {cl['value']}" if cl.get("value") else ""
    who = sorted({e["attributed_to"] for e in cl["support"] if e.get("attributed_to")})[:2]
    per = f"; per {', '.join(who)}" if who else ""
    first = f"; first reported {cl['first_reported_at']}" if cl.get("first_reported_at") else ""
    flags = []
    if cl["dispute"]:
        deniers = sorted({e.get("attributed_to") or e["outlet"] for e in cl["dispute"]})
        flags.append(f"disputed by {', '.join(deniers[:3])}")
    if cl.get("value_conflict"):
        flags.append("sources give conflicting figures")
    status = cl["status"] or "no supporting source; denial only"
    if status == "charged" and cl["predicate"] != "CHARGED_IN":
        status = "charged: alleged in a charging document"  # the subject is not thereby a defendant
    extra = f"; {'; '.join(flags)}" if flags else ""
    return (
        f"{names[cl['subject']]} {cl['predicate']}{q} {names[cl['object']]}{v} "
        f"({status}; {cl['n_sources']} source{'s' if cl['n_sources'] != 1 else ''}{per}{first}{extra})"
    )


def build_context(question: str, as_of: str | None = None) -> Context:
    from yarn.retrieval.graph_expand import expand
    from yarn.retrieval.search import search_debug

    # Two different dates. The timeline's as_of filters what had been *published*. A date in the question
    # bounds *events*: a later article may report what the board said earlier, so we keep every source
    # and tell the model the cutoff instead.
    events_by = as_of_from_question(question)
    st = store()
    claims, yarn = st.snapshot(as_of)
    by_claim = {c["id"]: c for c in claims}
    edge_of = {cid: y["id"] for y in yarn for cid in y["claim_ids"]}
    names = {e: v["canonical_name"] for e, v in st.entities.items()}

    # chunks: graph-mode retrieval, restricted to articles published by as_of
    hits, info = search_debug(question, mode="graph", k=MAX_CHUNKS, as_of=as_of)
    blocks = []
    for i, h in enumerate(hits, 1):
        ch = st.chunks[h["chunk_id"]]
        blocks.append(
            Block(
                f"C{i}",
                "chunk",
                f"{h['text']} ({h['outlet']}, {h['published_at']})",
                {
                    "chunk_id": h["chunk_id"],
                    "article_id": h["article_id"],
                    "start": ch["char_start"],
                    "end": ch["char_end"],
                    "outlet": h["outlet"],
                    "published_at": h["published_at"],
                },
            )
        )

    # claims, in priority order: path hops; claims between two entities the question names;
    # claims evidenced by the retrieved chunks (by chunk rank); the rest of the 1-hop neighbourhood
    ctx = expand(question)

    def strength(cid: str) -> tuple:
        # cid breaks ties: set iteration order varies per process, and so would the prompt (and its cache key)
        return (-STATUS_RANK.get(by_claim[cid]["status"] or "", 0), -by_claim[cid]["n_sources"], cid)

    path_claims = [cid for p in ctx.paths for h in p["hops"] for cid in h["claim_ids"]]
    linked = set(ctx.linked)
    between = sorted(
        (c["id"] for c in claims if c["subject"] in linked and c["object"] in linked), key=strength
    )
    rank_of = {h["chunk_id"]: r for r, h in enumerate(hits)}
    from_chunks = sorted(
        (c["id"] for c in claims if any(e["chunk_id"] in rank_of for e in c["support"] + c["dispute"])),
        key=lambda cid: min(
            rank_of.get(e["chunk_id"], 99) for e in by_claim[cid]["support"] + by_claim[cid]["dispute"]
        ),
    )
    hood = sorted((cid for cid in ctx.claim_ids if cid in by_claim), key=strength)
    chosen: list[str] = []
    for cid in path_claims + between + from_chunks + hood:
        if cid in by_claim and cid not in chosen:
            chosen.append(cid)
    for i, cid in enumerate(chosen[:MAX_CLAIMS], 1):
        blocks.append(
            Block(
                f"K{i}",
                "claim",
                claim_line(by_claim[cid], names),
                {
                    "claim_id": cid,
                    "edge_id": edge_of.get(cid),
                    "subject": by_claim[cid]["subject"],
                    "object": by_claim[cid]["object"],
                },
            )
        )
    path_edges = {edge_of[c] for c in path_claims if c in edge_of}
    return Context(question, as_of, blocks, info.get("linked", ctx.linked), ctx.paths, path_edges, events_by)
