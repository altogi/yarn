"""Entity resolution: mentions -> canonical entities (PROJECT_YARN.md §8.7).

Stages, in order, each logged to resolution_log.jsonl:
  1. normalise every mention; exact alias match against aliases.yaml (+ aliases_extra.yaml)
  2. rapidfuzz token_sort_ratio >= 90 within the same type
  3. LLM adjudication for remaining look-alike pairs (token subset, or ratio 75-89)
  4. surname-only people: link to the one full-named person with that surname in the same
     article; ask the LLM when there are several; fall back to a unique match in the corpus
  5. legal cases: a generic mention ("the indictment") is identified by its defendants;
     mentions sharing a defendant are one case, named by its caption when a source gives one
Never merged: a never_merge_with pair, two people who share only a surname, or a DOJ
placeholder (Company-1, the U.S. Manufacturer) with anything.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import yaml
from rapidfuzz import fuzz

from yarn import llm
from yarn.config import CACHE, FIXTURES, PROCESSED, settings
from yarn.extract.run import EXTRACTIONS
from yarn.ingest.pipeline import CHUNKS, read_jsonl, write_jsonl
from yarn.resolve.names import is_placeholder, normalise, surname_tokens

ENTITIES = PROCESSED / "entities.jsonl"
MENTIONS = PROCESSED / "mentions.jsonl"
LOG = PROCESSED / "resolution_log.jsonl"
ADJ_CACHE = CACHE / "resolve"
FUZZ_MERGE = 90
FUZZ_CANDIDATE = 75
GENERIC_CASE = {
    "indictment",
    "superseding indictment",
    "criminal complaint",
    "federal criminal complaint",
    "complaint",
    "case",
    "criminal case",
    "information",
}
COUNTRY_WORDS = {"us", "singapore", "singaporean", "malaysia", "malaysian"}
GENERIC_BODY_HEADS = {
    "authorities",
    "officials",
    "investigators",
    "agencies",
    "agents",
    "government",
    "investigation",
    "prosecutors",
}


def entity_id(etype: str, name: str) -> str:
    return "e_" + hashlib.sha1(f"{etype}|{name}".encode()).hexdigest()[:12]


@dataclass
class Cluster:
    key: str
    type: str
    names: Counter = field(default_factory=Counter)  # surface -> count
    descriptors: Counter = field(default_factory=Counter)
    canonical: str | None = None  # set when it came from the alias file
    alias_descriptor: str | None = None
    never: set = field(default_factory=set)  # canonical names it must not merge with

    @property
    def name(self) -> str:
        if self.canonical:
            return self.canonical
        if self.type == "Person":  # the fullest form, not the most frequent ("Fanyue Gong", not "Gong")
            return max(self.names, key=lambda n: (len(normalise(n, "Person").split()), self.names[n]))
        return self.names.most_common(1)[0][0]

    @property
    def norm(self) -> str:
        return normalise(self.name, self.type)


class UnionFind:
    def __init__(self):
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> str:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra
        return ra


class Resolver:
    def __init__(self, rows: list[dict], log=print):
        self.rows = rows
        self.log_rows: list[dict] = []
        self.say = log
        self.alias_index: dict[str, dict] = {}
        for path in (FIXTURES / "aliases.yaml", FIXTURES.parent / "aliases_extra.yaml"):
            for rec in yaml.safe_load(path.read_text()):
                for n in [rec["canonical"], *(rec.get("aliases") or [])]:
                    norm = normalise(n, rec["type"])
                    self.alias_index[norm] = rec
                    head, _, rest = norm.partition(" ")
                    if head in COUNTRY_WORDS and rest:  # "malaysia ministry of ..." also as "ministry of ..."
                        self.alias_index.setdefault(rest, rec)
        self.clusters: dict[str, Cluster] = {}
        self.uf = UnionFind()
        self.mention_cluster: dict[tuple[str, str], str] = {}  # (chunk_id, surface) -> cluster key
        self.llm_calls = 0
        self.chunk_text = {c["id"]: c["text"] for c in read_jsonl(CHUNKS)}

    def lookup_alias(self, n: str) -> dict | None:
        """Exact alias match, also trying the name without a leading country word ("singapore mha")."""
        if n in self.alias_index:
            return self.alias_index[n]
        head, _, rest = n.partition(" ")
        if head in COUNTRY_WORDS and rest in self.alias_index:
            return self.alias_index[rest]
        return None

    def log(self, stage: str, decision: str, **kw) -> None:
        self.log_rows.append({"stage": stage, "decision": decision, **kw})

    # -- stage 1: aliases ------------------------------------------------------------------
    def add_mentions(self) -> None:
        self.surname_mentions = []  # (chunk_id, article_id, surface)
        self.case_mentions = []
        for r in self.rows:
            for e in r["entities"]:
                surface, etype = e["surface"], e["type"]
                n = normalise(surface, etype)
                if not n:
                    continue
                if etype == "LegalCase":
                    self.case_mentions.append((r["chunk_id"], r["article_id"], surface, n))
                    continue
                if etype == "Person" and len(n.split()) == 1 and n not in self.alias_index:
                    self.surname_mentions.append((r["chunk_id"], r["article_id"], surface, n))
                    continue
                rec = self.lookup_alias(n)
                if rec:
                    key = f"canon:{rec['canonical']}"
                    c = self.clusters.setdefault(key, Cluster(key, rec["type"]))
                    c.canonical, c.alias_descriptor = rec["canonical"], rec.get("descriptor")
                    c.never = set(rec.get("never_merge_with") or [])
                    if normalise(rec["canonical"], rec["type"]) != n:
                        self.log("alias", "merge", surface=surface, into=rec["canonical"])
                else:
                    key = f"{etype}:{n}"
                    c = self.clusters.setdefault(key, Cluster(key, etype))
                c.names[surface] += 1
                if e.get("descriptor"):
                    c.descriptors[e["descriptor"]] += 1
                self.mention_cluster[(r["chunk_id"], surface)] = key
                self.uf.find(key)

    def _blocked(self, a: Cluster, b: Cluster) -> str | None:
        if a.canonical and b.canonical:
            return "both canonical"  # distinct alias-file entries are distinct entities
        if a.name in b.never or b.name in a.never:
            return "never_merge_with"
        if is_placeholder(a.norm) or is_placeholder(b.norm):
            return "placeholder"
        if a.type == "Person":
            ta, tb = a.norm.split(), b.norm.split()
            same_surname = bool(surname_tokens(a.norm) & surname_tokens(b.norm))
            if same_surname and fuzz.ratio(" ".join(ta[:-1]), " ".join(tb[:-1])) < 80:
                return "share only a surname"
        return None

    def _roots(self) -> dict[str, list[Cluster]]:
        groups = defaultdict(list)
        for k, c in self.clusters.items():
            groups[self.uf.find(k)].append(c)
        return groups

    def _rep(self, root: str) -> Cluster:
        members = self._roots()[root]
        canon = [m for m in members if m.canonical]
        return canon[0] if canon else max(members, key=lambda m: sum(m.names.values()))

    # -- stage 2: fuzzy --------------------------------------------------------------------
    def fuzzy(self) -> None:
        by_type = defaultdict(list)
        for c in self.clusters.values():
            by_type[c.type].append(c)
        self.candidates = []
        for cs in by_type.values():
            cs.sort(key=lambda c: (not c.canonical, -sum(c.names.values())))  # anchors first
            for i, a in enumerate(cs):
                for b in cs[i + 1 :]:
                    if self.uf.find(a.key) == self.uf.find(b.key):
                        continue
                    score = fuzz.token_sort_ratio(a.norm, b.norm)
                    ta, tb = set(a.norm.split()), set(b.norm.split())
                    subset = (ta <= tb or tb <= ta) and len(ta | tb) > 1
                    if score < FUZZ_CANDIDATE and not subset:
                        continue
                    blocked = self._blocked(a, b)
                    if blocked:
                        self.log("fuzzy", "blocked", a=a.name, b=b.name, score=score, reason=blocked)
                        continue
                    if score >= FUZZ_MERGE:
                        self.uf.union(a.key, b.key)
                        self.log("fuzzy", "merge", a=a.name, b=b.name, score=score)
                    else:
                        self.candidates.append((a, b, score))

    # -- stage 3: LLM adjudication ---------------------------------------------------------
    def _context(self, c: Cluster, k: int = 2) -> list[str]:
        out = []
        for r in self.rows:
            for cl in r["claims"]:
                if cl["subject"] in c.names or cl["object"] in c.names:
                    out.append(f'{r["outlet"]}: "{cl["quote"]}"')
                    break
            if len(out) >= k:
                break
        return out

    def _ask(self, prompt: str, purpose: str, schema: dict) -> dict:
        key = hashlib.sha256(json.dumps([prompt, settings.extract_model]).encode()).hexdigest()[:24]
        path = ADJ_CACHE / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text())
        tool = {
            "name": "record_decision",
            "description": "Record the decision.",
            "strict": True,
            "input_schema": schema,
        }
        msg = llm.create(
            "phase4",
            purpose,
            model=settings.extract_model,
            max_tokens=2000,
            tools=[tool],
            tool_choice={"type": "auto"},
            output_config={"effort": "low"},
            system="You resolve entity mentions for an evidence graph about export controls "
            "on AI chips. Decide only from the information given; when unsure, say they "
            "differ. Always answer by calling record_decision.",
            messages=[{"role": "user", "content": prompt}],
        )
        self.llm_calls += 1
        res = next((b.input for b in msg.content if b.type == "tool_use"), None)
        if res is None:
            return {"same": False, "reason": "no decision returned"}
        ADJ_CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(res))
        return res

    def adjudicate(self) -> None:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["same", "reason"],
            "properties": {"same": {"type": "boolean"}, "reason": {"type": "string"}},
        }
        for a, b, score in self.candidates:
            if self.uf.find(a.key) == self.uf.find(b.key):
                continue

            def card(c: Cluster) -> str:
                desc = c.alias_descriptor or ", ".join(d for d, _ in c.descriptors.most_common(3)) or "none"
                ctx = "\n".join(f"  - {q}" for q in self._context(c)) or "  - (no claim context)"
                return (
                    f'Name: "{c.name}" (type {c.type}; also written {sorted(c.names)[:4]})\n'
                    f"Descriptors: {desc}\nContext:\n{ctx}"
                )

            prompt = (
                "Are these two mentions the same real-world entity?\n\n"
                f"A.\n{card(a)}\n\nB.\n{card(b)}\n\n"
                "A parent and its subsidiary or local unit are different entities; so are a ministry "
                "and an agency inside it."
            )
            res = self._ask(prompt, "adjudicate", schema)
            self.log(
                "llm",
                "merge" if res["same"] else "keep_apart",
                a=a.name,
                b=b.name,
                score=score,
                reason=res["reason"],
            )
            if res["same"]:
                self.uf.union(a.key, b.key)

    # -- stage 4: surname-only people ------------------------------------------------------
    def surnames(self) -> None:
        roots = self._roots()
        people = {r: self._rep(r) for r, ms in roots.items() if ms[0].type == "Person"}
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["choice", "reason"],
            "properties": {"choice": {"type": "string"}, "reason": {"type": "string"}},
        }
        chunk_text = {r["chunk_id"]: r for r in self.rows}
        for chunk_id, _article_id, surface, n in self.surname_mentions:
            # Candidates are every full-named person in the corpus with this surname. Uniqueness
            # within one article is not enough: an article that names only Alice Huang in full can
            # still say "Huang resigned after 33 years" about Jensen Huang.
            local = [r for r in people if n in surname_tokens(people[r].norm)]
            stage = "surname_unique" if len(local) == 1 else "surname_ambiguous"
            if len(local) == 1:
                root = local[0]
            elif len(local) > 1:
                names = sorted(people[r].name for r in local)
                text = self.chunk_text[chunk_id]
                windows, pos = [], text.find(surface)
                while pos >= 0 and len(windows) < 3:
                    windows.append(text[max(0, pos - 250) : pos + 250].replace("\n", " "))
                    pos = text.find(surface, pos + 250)
                prompt = (
                    f'In this {chunk_text[chunk_id]["outlet"]} article, who does "{surface}" refer to? '
                    f"Candidates: {names}.\nPassages:\n"
                    + "\n---\n".join(windows)
                    + '\nAnswer with one candidate\'s exact name, or "unclear" if the passages '
                    "don't settle it."
                )
                res = self._ask(prompt, "surname", schema)
                pick = [r for r in local if people[r].name == res["choice"]]
                self.log(
                    "llm",
                    "surname",
                    surface=surface,
                    chunk=chunk_id,
                    candidates=names,
                    choice=res["choice"],
                    reason=res["reason"],
                )
                if not pick:
                    root = None
                else:
                    root = pick[0]
            else:
                root = None
            if root is None:
                key = f"Person:{n}"
                c = self.clusters.setdefault(key, Cluster(key, "Person"))
                c.names[surface] += 1
                self.uf.find(key)
                self.log(stage, "unresolved", surface=surface, chunk=chunk_id)
            else:
                key = root
                self.clusters[self._rep(root).key].names[surface] += 1
                self.log(stage, "link", surface=surface, chunk=chunk_id, to=people[root].name)
            self.mention_cluster[(chunk_id, surface)] = key

    # -- stage 5: legal cases --------------------------------------------------------------
    def cases(self) -> None:
        def mkey(article_id: str, n: str) -> str:
            return f"{article_id}|{n}" if n in GENERIC_CASE else f"named|{n}"

        defendants = defaultdict(set)  # case mention key -> person roots
        for r in self.rows:
            for cl in r["claims"]:
                if cl["predicate"] in ("CHARGED_IN", "PLEADED_GUILTY_IN"):
                    pk = self.mention_cluster.get((r["chunk_id"], cl["subject"]))
                    if pk:
                        defendants[mkey(r["article_id"], normalise(cl["object"]))].add(self.uf.find(pk))
        cuf = UnionFind()
        names: dict[str, Counter] = defaultdict(Counter)
        for chunk_id, article_id, surface, n in self.case_mentions:
            m = mkey(article_id, n)
            cuf.find(m)
            names[m][surface] += 1
            self.mention_cluster[(chunk_id, surface)] = "case:" + m
            defendants.setdefault(m, set())
        by_defendant = defaultdict(list)
        for m, people in defendants.items():
            if m in cuf.parent:
                for p in people:
                    by_defendant[p].append(m)
        for mkeys in by_defendant.values():
            for m in mkeys[1:]:
                cuf.union(mkeys[0], m)
        groups = defaultdict(list)
        for m in cuf.parent:
            groups[cuf.find(m)].append(m)
        self.case_names = {}
        roots = self._roots()
        for members in groups.values():
            surfaces = Counter()
            for m in members:
                surfaces.update(names[m])
            caption = [s for s in surfaces if " v. " in s or " v " in s]
            specific = [s for s, _ in surfaces.most_common() if normalise(s) not in GENERIC_CASE]
            people = {p for m in members for p in defendants.get(m, set())}
            if caption:
                name = caption[0]
            elif specific:
                name = specific[0]
            elif people:
                ppl = sorted(self._rep(p).name for p in people if p in roots)[:2]
                name = "Case against " + " and ".join(ppl)
            else:
                name = surfaces.most_common(1)[0][0]
            for m in members:
                self.case_names["case:" + m] = name
            self.log(
                "case",
                "group",
                name=name,
                mentions=sorted(surfaces),
                defendants=sorted(self._rep(p).name for p in people if p in roots),
            )

    # -- output ----------------------------------------------------------------------------
    def build(self) -> tuple[list[dict], list[dict]]:
        self.add_mentions()
        self.fuzzy()
        self.adjudicate()
        self.surnames()
        self.cases()
        entities: dict[str, dict] = {}
        mention_rows = []
        roots = self._roots()
        rep_of = {root: self._rep(root) for root in roots}
        for (chunk_id, surface), key in self.mention_cluster.items():
            if key.startswith("case:"):
                name, etype = self.case_names[key], "LegalCase"
                aliases, desc = {surface}, None
            else:
                root = self.uf.find(key)
                rep = rep_of[root]
                name, etype = rep.name, rep.type
                aliases = set().union(*(m.names for m in roots[root]))
                desc = rep.alias_descriptor or next(
                    (d for m in roots[root] for d, _ in m.descriptors.most_common(1)), None
                )
            eid = entity_id(etype, name)
            ent = entities.setdefault(
                eid,
                {
                    "id": eid,
                    "type": etype,
                    "canonical_name": name,
                    "aliases": set(),
                    "descriptor": desc,
                    "n_mentions": 0,
                },
            )
            ent["aliases"] |= aliases
            ent["n_mentions"] += 1
            norm = normalise(name, etype)
            ent["generic"] = etype == "GovernmentBody" and bool(set(norm.split()) & GENERIC_BODY_HEADS)
            ent["placeholder"] = is_placeholder(norm)
            mention_rows.append({"chunk_id": chunk_id, "surface": surface, "entity_id": eid})
        out = []
        for e in entities.values():
            e["aliases"] = sorted(a for a in e["aliases"] if a != e["canonical_name"])
            out.append(e)
        return sorted(out, key=lambda e: -e["n_mentions"]), mention_rows


def resolve(log=print) -> dict:
    rows = read_jsonl(EXTRACTIONS)
    r = Resolver(rows, log)
    entities, mentions = r.build()
    write_jsonl(ENTITIES, entities)
    write_jsonl(MENTIONS, mentions)
    write_jsonl(LOG, r.log_rows)
    return {
        "entities": len(entities),
        "by_type": Counter(e["type"] for e in entities),
        "mentions": len(mentions),
        "llm_calls": r.llm_calls,
        "decisions": Counter(f"{x['stage']}:{x['decision']}" for x in r.log_rows),
    }
