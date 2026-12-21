"""Build the claim graph from extractions + resolution (PROJECT_YARN.md §7, §8 step 8).

Pure Python first (build_graph -> claims, evidence, yarn rows, also written as jsonl), then a
loader that writes it to Neo4j. Keeping the logic out of Cypher makes it testable and readable.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict

from yarn.config import PROCESSED
from yarn.extract.run import EXTRACTIONS
from yarn.extract.schema import STATUS_RANK
from yarn.ingest.pipeline import ARTICLES, read_jsonl, write_jsonl
from yarn.resolve.resolve import ENTITIES, MENTIONS

CLAIMS = PROCESSED / "claims.jsonl"
YARN = PROCESSED / "yarn.jsonl"
DROPPED = PROCESSED / "dropped_after_resolution.jsonl"
ENTITY_LABELS = {"Person", "Organization", "GovernmentBody", "Location", "Product", "LegalCase"}


def _norm(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split()).strip()
    return v.lower() if v else None


AMOUNT = re.compile(r"(\d+(?:\.\d+)?)\s*(bn|billion|b\b|million|mn|m\b)?", re.I)
SCALE = {"bn": 1e9, "billion": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "m": 1e6}


def parse_amount(value: str | None) -> float | None:
    """First money-like amount in a value string: "about $4.8bn" -> 4.8e9; None if no number."""
    if not value or not re.search(r"[$€£]|us\$|dollar|bn|billion|million", value, re.I):
        return None
    m = AMOUNT.search(value)
    if not m:
        return None
    return float(m.group(1)) * SCALE.get((m.group(2) or "").lower(), 1)


def claim_id(s: str, p: str, o: str, qualifier: str | None, value: str | None) -> str:
    return "cl_" + hashlib.sha1(f"{s}|{p}|{o}|{qualifier}|{value}".encode()).hexdigest()[:12]


def build_graph() -> dict:
    articles = {a["id"]: a for a in read_jsonl(ARTICLES)}
    syndicated = defaultdict(list)  # original id -> copies' outlets
    for a in articles.values():
        if a.get("syndicated_from"):
            syndicated[a["syndicated_from"]].append(a["outlet"])
    entities = {e["id"]: e for e in read_jsonl(ENTITIES)}
    ent_of = {(m["chunk_id"], m["surface"]): m["entity_id"] for m in read_jsonl(MENTIONS)}

    claims: dict[str, dict] = {}
    seen_evidence: dict[tuple, dict] = {}
    denials = []
    dropped = []
    for row in read_jsonl(EXTRACTIONS):
        art = articles[row["article_id"]]
        for c in row["claims"]:
            s = ent_of.get((row["chunk_id"], c["subject"]))
            o = ent_of.get((row["chunk_id"], c["object"]))
            if s is None or o is None or s == o:
                dropped.append(
                    {
                        "chunk_id": row["chunk_id"],
                        "claim": c,
                        "reason": "self_loop_after_resolution" if s and s == o else "unresolved",
                    }
                )
                continue
            ev = {
                "chunk_id": row["chunk_id"],
                "article_id": row["article_id"],
                "outlet": art["outlet"],
                "published_at": art.get("published_at"),
                "quote": c["quote"],
                "status": c["status"],
                "attributed_to": c.get("attributed_to"),
                "char_start": c["char_start"],
                "char_end": c["char_end"],
                "article_char_start": c["article_char_start"],
                "article_char_end": c["article_char_end"],
                "event_date": c.get("event_date"),
            }
            if c["polarity"] == "denies":
                denials.append((s, c["predicate"], o, ev))
                continue
            q, v = _norm(c.get("qualifier")), _norm(c.get("value"))
            cid = claim_id(s, c["predicate"], o, q, v)
            # the same quote in two overlapping chunks is one piece of evidence
            ekey = (cid, ev["article_id"], ev["article_char_start"], ev["article_char_end"])
            cl = claims.setdefault(
                cid,
                {
                    "id": cid,
                    "subject": s,
                    "predicate": c["predicate"],
                    "object": o,
                    "qualifier": q,
                    "value": v,
                    "support": [],
                    "dispute": [],
                },
            )
            prev = seen_evidence.get(ekey)
            if prev is None:
                seen_evidence[ekey] = ev
                cl["support"].append(ev)
            elif STATUS_RANK[ev["status"]] > STATUS_RANK[prev["status"]]:
                # same quote seen through two overlapping chunks, judged differently: both passed
                # verification, so keep the stronger licensed reading (status = highest evidence)
                prev.update(status=ev["status"], attributed_to=ev["attributed_to"] or prev["attributed_to"])

    # denials attach to every claim with the same subject, predicate and object
    by_spo = defaultdict(list)
    for cl in claims.values():
        by_spo[(cl["subject"], cl["predicate"], cl["object"])].append(cl)
    for s, p, o, ev in denials:
        targets = by_spo.get((s, p, o))
        if not targets:  # a denial of something no source in our corpus affirms
            cid = claim_id(s, p, o, None, None)
            cl = {
                "id": cid,
                "subject": s,
                "predicate": p,
                "object": o,
                "qualifier": None,
                "value": None,
                "support": [],
                "dispute": [],
            }
            claims[cid] = cl
            by_spo[(s, p, o)] = targets = [cl]
        for cl in targets:
            if all(
                (d["article_id"], d["article_char_start"]) != (ev["article_id"], ev["article_char_start"])
                for d in cl["dispute"]
            ):
                cl["dispute"].append(ev)

    raw = list(claims.values())
    derived, yarn = derive(raw, syndicated)
    claims = {c["id"]: c for c in derived}
    write_jsonl(CLAIMS, list(claims.values()))
    write_jsonl(YARN, yarn)
    write_jsonl(DROPPED, dropped)
    return {
        "entities": entities,
        "claims": list(claims.values()),
        "yarn": yarn,
        "dropped": dropped,
        "mentions": ent_of,
    }


def yarn_id(s: str, p: str, o: str) -> str:
    return "y_" + hashlib.sha1(f"{s}|{p}|{o}".encode()).hexdigest()[:12]


def derive(claims: list[dict], syndicated: dict | None = None, as_of: str | None = None):
    """Derived claim fields (§7.4) and YARN edges, from evidence reported on or before `as_of`.

    Pure: returns new claim dicts and edges; the input is not modified. With as_of=None every
    piece of evidence counts (this is what `pin load` writes); the API's timeline passes a date.
    """
    syndicated = syndicated or {}

    def visible(e: dict) -> bool:
        return as_of is None or (e.get("published_at") is not None and e["published_at"] <= as_of)

    out = []
    for cl in claims:
        sup = [e for e in cl["support"] if visible(e)]
        dis = [e for e in cl["dispute"] if visible(e)]
        if sup or dis:
            out.append({**cl, "support": sup, "dispute": dis})
    by_spo = defaultdict(list)
    for cl in out:
        by_spo[(cl["subject"], cl["predicate"], cl["object"])].append(cl)
    for group in by_spo.values():
        # conflicting amounts (§4.4): distinct parsed figures among supported claims, so
        # "about $4.8bn" and "more than $4.8bn" agree while "$4.8bn" and "$4.6bn" conflict
        amounts = {round(a, -8) for cl in group if cl["support"] and (a := parse_amount(cl["value"]))}
        for cl in group:
            sup = cl["support"]
            cl["status"] = max((e["status"] for e in sup), key=STATUS_RANK.get) if sup else None
            cl["first_reported_at"] = min((e["published_at"] for e in sup if e["published_at"]), default=None)
            cl["n_sources"] = len({e["outlet"] for e in sup})
            cl["n_outlets_incl_syndication"] = len(
                {e["outlet"] for e in sup} | {o for e in sup for o in syndicated.get(e["article_id"], [])}
            )
            cl["value_conflict"] = len(amounts) > 1 and parse_amount(cl["value"]) is not None
            cl["disputed"] = bool(cl["dispute"]) or cl["value_conflict"]

    # YARN edges: one per (subject, predicate, object) with at least one supported claim
    yarn = []
    for (s, p, o), group in by_spo.items():
        sup = [cl for cl in group if cl["support"]]
        if not sup:
            continue
        yarn.append(
            {
                "id": yarn_id(s, p, o),
                "subject": s,
                "object": o,
                "predicate": p,
                "status": max((cl["status"] for cl in sup), key=STATUS_RANK.get),
                "n_sources": len({e["outlet"] for cl in sup for e in cl["support"]}),
                "disputed": any(cl["disputed"] for cl in group),
                "value_conflict": any(cl["value_conflict"] for cl in group),
                "claim_ids": sorted(cl["id"] for cl in group),
                "first_reported_at": min(
                    (cl["first_reported_at"] for cl in sup if cl["first_reported_at"]), default=None
                ),
                "qualifiers": sorted({cl["qualifier"] for cl in sup if cl["qualifier"]}),
            }
        )
    return out, yarn


def load_graph(log=print) -> dict:
    from yarn.graph.db import driver

    g = build_graph()
    with driver().session() as s:
        # Entities and claims are rebuilt from scratch: ids are content hashes, so a rebuild is
        # deterministic, and stale entities from an earlier resolution can't linger.
        s.run("MATCH (n) WHERE n:Entity OR n:Claim DETACH DELETE n")
        ents = list(g["entities"].values())
        for label in ENTITY_LABELS:
            rows = [
                {
                    k: e.get(k)
                    for k in (
                        "id",
                        "canonical_name",
                        "aliases",
                        "descriptor",
                        "n_mentions",
                        "generic",
                        "placeholder",
                    )
                }
                for e in ents
                if e["type"] == label
            ]
            s.run(f"UNWIND $rows AS r MERGE (e:Entity:{label} {{id: r.id}}) SET e += r", rows=rows)
        mentions = [{"chunk_id": c, "surface": sf, "eid": eid} for (c, sf), eid in g["mentions"].items()]
        s.run(
            "UNWIND $rows AS r MATCH (c:Chunk {id: r.chunk_id}), (e:Entity {id: r.eid}) "
            "MERGE (c)-[m:MENTIONS {surface_form: r.surface}]->(e)",
            rows=mentions,
        )
        crow = [
            {
                k: cl[k]
                for k in (
                    "id",
                    "predicate",
                    "qualifier",
                    "value",
                    "status",
                    "first_reported_at",
                    "n_sources",
                    "n_outlets_incl_syndication",
                    "disputed",
                    "value_conflict",
                    "subject",
                    "object",
                )
            }
            for cl in g["claims"]
        ]
        s.run(
            "UNWIND $rows AS r MERGE (c:Claim {id: r.id}) SET c.predicate = r.predicate, "
            "c.qualifier = r.qualifier, c.value = r.value, c.status = r.status, "
            "c.first_reported_at = r.first_reported_at, c.n_sources = r.n_sources, "
            "c.n_outlets_incl_syndication = r.n_outlets_incl_syndication, c.disputed = r.disputed, "
            "c.value_conflict = r.value_conflict "
            "WITH c, r MATCH (s:Entity {id: r.subject}), (o:Entity {id: r.object}) "
            "MERGE (c)-[:SUBJECT]->(s) MERGE (c)-[:OBJECT]->(o)",
            rows=crow,
        )
        for rel, field in (("SUPPORTED_BY", "support"), ("DISPUTED_BY", "dispute")):
            ev = [
                {
                    "claim": cl["id"],
                    **{
                        k: e[k]
                        for k in (
                            "chunk_id",
                            "quote",
                            "status",
                            "attributed_to",
                            "char_start",
                            "char_end",
                            "event_date",
                        )
                    },
                }
                for cl in g["claims"]
                for e in cl[field]
            ]
            s.run(
                f"UNWIND $rows AS r MATCH (c:Claim {{id: r.claim}}), (k:Chunk {{id: r.chunk_id}}) "
                f"CREATE (c)-[:{rel} {{quote: r.quote, status: r.status, attributed_to: r.attributed_to, "
                "char_start: r.char_start, char_end: r.char_end, event_date: r.event_date}]->(k)",
                rows=ev,
            )
        s.run(
            "UNWIND $rows AS r MATCH (a:Entity {id: r.subject}), (b:Entity {id: r.object}) "
            "CREATE (a)-[:YARN {id: r.id, predicate: r.predicate, status: r.status, n_sources: r.n_sources, "
            "disputed: r.disputed, value_conflict: r.value_conflict, claim_ids: r.claim_ids, "
            "first_reported_at: r.first_reported_at, qualifiers: r.qualifiers}]->(b)",
            rows=g["yarn"],
        )
        counts = s.run(
            "MATCH (e:Entity) WITH count(e) AS e MATCH (c:Claim) WITH e, count(c) AS c "
            "MATCH ()-[y:YARN]->() WITH e, c, count(y) AS y "
            "MATCH ()-[sb:SUPPORTED_BY]->() WITH e, c, y, count(sb) AS sb "
            "OPTIONAL MATCH ()-[d:DISPUTED_BY]->() "
            "RETURN e, c, y, sb, count(d) AS d"
        ).single()
    return {
        "entities": counts["e"],
        "claims": counts["c"],
        "yarn": counts["y"],
        "supported_by": counts["sb"],
        "disputed_by": counts["d"],
        "dropped_after_resolution": Counter(d["reason"] for d in g["dropped"]),
    }
