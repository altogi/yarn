"""In-memory snapshot of the pipeline's outputs, for the board endpoints.

The board is a small projection (≈100 entities, ≈150 claims), and the timeline needs claim status
re-derived per date. So the API reads the same files `pin load` writes to Neo4j and re-runs the
pure `derive()` for each `as_of`. Neo4j serves search (vector + full-text) and graph expansion.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

from yarn.extract.schema import STATUS_RANK
from yarn.graph.claims import CLAIMS, derive
from yarn.ingest.pipeline import ARTICLES, CHUNKS, TEXT_DIR, read_jsonl
from yarn.resolve.resolve import ENTITIES, MENTIONS


@dataclass
class Store:
    articles: dict[str, dict]
    chunks: dict[str, dict]
    entities: dict[str, dict]
    claims: list[dict]  # raw claims: evidence lists, no as_of applied
    syndicated: dict[str, list[str]]  # original article id -> copy ids
    chunk_entities: dict[str, set[str]] = field(default_factory=dict)
    chunk_claims: dict[str, set[str]] = field(default_factory=dict)

    # -- derived views -------------------------------------------------------------
    def snapshot(self, as_of: str | None = None) -> tuple[list[dict], list[dict]]:
        outlets = {k: [self.articles[c]["outlet"] for c in v] for k, v in self.syndicated.items()}
        return derive(self.claims, outlets, as_of)

    def graph(self, as_of: str | None = None, min_status: str = "reported") -> dict:
        _, yarn = self.snapshot(as_of)
        floor = STATUS_RANK[min_status]
        edges = [y for y in yarn if STATUS_RANK[y["status"]] >= floor]
        ids = {y["subject"] for y in edges} | {y["object"] for y in edges}
        from yarn.graph.communities import colour_map

        comm = colour_map()
        nodes = [{**self.node(self.entities[i]), "community": comm.get(i)} for i in sorted(ids)]
        return {
            "as_of": as_of,
            "min_status": min_status,
            "nodes": nodes,
            "edges": [
                {
                    "id": y["id"],
                    "source": y["subject"],
                    "target": y["object"],
                    **{k: y[k] for k in ("predicate", "status", "n_sources", "disputed", "value_conflict")},
                    **{k: y[k] for k in ("first_reported_at", "qualifiers", "claim_ids")},
                }
                for y in edges
            ],
        }

    def node(self, e: dict) -> dict:
        return {
            "id": e["id"],
            "type": e["type"],
            "label": e["canonical_name"],
            "descriptor": _clean_descriptor(e.get("descriptor")),
            "n_mentions": e["n_mentions"],
            "placeholder": e["placeholder"],
            "generic": not e["placeholder"] and _generic(e),
        }

    def article_list(self, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
        claims_of = defaultdict(set)
        for cl in self.claims:
            for e in cl["support"]:
                claims_of[e["article_id"]].add(cl["id"])
        out = []
        for a in self.articles.values():
            if a.get("syndicated_from"):
                continue  # copies fold under their original
            d = a.get("published_at")
            if (date_from and d and d < date_from) or (date_to and d and d > date_to):
                continue
            out.append(
                {
                    **{
                        k: a.get(k)
                        for k in ("id", "outlet", "title", "published_at", "url", "paywalled", "tier")
                    },
                    "n_claims": len(claims_of[a["id"]]),
                    "copies": [
                        {"id": c, "outlet": self.articles[c]["outlet"], "url": self.articles[c]["url"]}
                        for c in self.syndicated.get(a["id"], [])
                    ],
                }
            )
        return sorted(out, key=lambda a: (a["published_at"] or "", a["id"]), reverse=True)

    def article(self, aid: str, with_text: bool = True) -> dict | None:
        a = self.articles.get(aid)
        if a is None:
            return None
        chunk_ids = [c for c, ch in self.chunks.items() if ch["article_id"] == aid]
        evidence = [
            {
                "claim_id": cl["id"],
                **{k: e[k] for k in ("quote", "status", "attributed_to")},
                "start": e["article_char_start"],
                "end": e["article_char_end"],
            }
            for cl in self.claims
            for e in cl["support"]
            if e["article_id"] == aid
        ]
        claim_ids = sorted({e["claim_id"] for e in evidence})
        _, yarn = self.snapshot()
        text = None
        if with_text and not a.get("paywalled") and (TEXT_DIR / f"{aid}.txt").exists():
            text = (TEXT_DIR / f"{aid}.txt").read_text()
        return {
            **{k: a.get(k) for k in ("id", "outlet", "title", "published_at", "url", "paywalled", "summary")},
            "syndicated_from": a.get("syndicated_from"),
            "excerpts": _excerpts(evidence),
            "evidence": evidence,
            "entity_ids": sorted({e for c in chunk_ids for e in self.chunk_entities.get(c, ())}),
            "claim_ids": claim_ids,
            "edge_ids": sorted(y["id"] for y in yarn if set(y["claim_ids"]) & set(claim_ids)),
            "text": text,  # full text is local only (§5 copyright); the UI shows it on request
        }

    def entity(self, eid: str) -> dict | None:
        e = self.entities.get(eid)
        if e is None:
            return None
        claims, yarn = self.snapshot()
        edge_of = {cid: y["id"] for y in yarn for cid in y["claim_ids"]}
        groups = defaultdict(list)
        for cl in claims:
            if eid not in (cl["subject"], cl["object"]):
                continue
            other = cl["object"] if cl["subject"] == eid else cl["subject"]
            groups[cl["predicate"]].append(
                {
                    "claim_id": cl["id"],
                    "edge_id": edge_of.get(cl["id"]),
                    "direction": "out" if cl["subject"] == eid else "in",
                    "other": self.node(self.entities[other]),
                    **{k: cl[k] for k in ("qualifier", "value", "status", "n_sources", "disputed")},
                    **{k: cl[k] for k in ("first_reported_at", "value_conflict")},
                    "n_denials": len(cl["dispute"]),
                }
            )
        return {**self.node(e), "aliases": e["aliases"], "claims_by_predicate": dict(groups)}

    def evidence(self, edge_id: str) -> dict | None:
        claims, yarn = self.snapshot()
        y = next((y for y in yarn if y["id"] == edge_id), None)
        if y is None:
            return None
        by_id = {c["id"]: c for c in claims}

        def ev(e: dict) -> dict:
            a = self.articles[e["article_id"]]
            return {
                **{
                    k: e[k]
                    for k in ("quote", "status", "attributed_to", "outlet", "published_at", "article_id")
                },
                "url": a["url"],
                "start": e["article_char_start"],
                "end": e["article_char_end"],
            }

        return {
            "edge": {
                **y,
                "source": self.node(self.entities[y["subject"]]),
                "target": self.node(self.entities[y["object"]]),
            },
            "claims": [
                {
                    **{
                        k: by_id[c][k]
                        for k in ("id", "qualifier", "value", "status", "n_sources", "disputed")
                    },
                    "value_conflict": by_id[c]["value_conflict"],
                    "supporting": sorted(
                        (ev(e) for e in by_id[c]["support"]), key=lambda x: x["published_at"] or ""
                    ),
                    "disputing": [ev(e) for e in by_id[c]["dispute"]],
                }
                for c in y["claim_ids"]
                if c in by_id
            ],
        }


def _excerpts(evidence: list[dict], n: int = 3) -> list[str]:
    """Up to n short quotes, strongest status first, no repeats (§5: summary + short excerpt + link)."""
    seen, out = set(), []
    for e in sorted(evidence, key=lambda e: -STATUS_RANK[e["status"]]):
        if e["quote"] not in seen:
            seen.add(e["quote"])
            out.append(e["quote"])
        if len(out) == n:
            break
    return out


@lru_cache(maxsize=1)
def store() -> Store:
    articles = {a["id"]: a for a in read_jsonl(ARTICLES)}
    syndicated = defaultdict(list)
    for a in articles.values():
        if a.get("syndicated_from"):
            syndicated[a["syndicated_from"]].append(a["id"])
    s = Store(
        articles=articles,
        chunks={c["id"]: c for c in read_jsonl(CHUNKS)},
        entities={e["id"]: e for e in read_jsonl(ENTITIES)},
        claims=read_jsonl(CLAIMS),
        syndicated=dict(syndicated),
    )
    ce = defaultdict(set)
    for m in read_jsonl(MENTIONS):
        if m.get("entity_id"):
            ce[m["chunk_id"]].add(m["entity_id"])
    cc = defaultdict(set)
    for cl in s.claims:
        for e in cl["support"]:
            cc[e["chunk_id"]].add(cl["id"])
    s.chunk_entities, s.chunk_claims = dict(ce), dict(cc)
    return s


_NOTE = re.compile(r"alias|\b[A-Z]{3,}_[A-Z_]+\b|^Object of the", re.I)
_GENERIC = re.compile(
    r"^(a|an|unnamed|unidentified)\s|\b(entities|officials|companies|individuals|customers)$", re.I
)


def _clean_descriptor(d: str | None) -> str | None:
    """Some alias-table descriptors carry notes for the resolver ("not an alias of ..."): not for readers."""
    if not d:
        return d
    keep = [s for s in re.split(r"(?<=[.])\s+", d) if not _NOTE.search(s)]
    return " ".join(keep).strip() or None


def _generic(e: dict) -> bool:
    """A description the sources used instead of a name ("Chinese entities", "a Malaysian company ...")."""
    return e["type"] in ("Person", "Organization", "GovernmentBody") and bool(
        _GENERIC.search(e["canonical_name"])
    )
