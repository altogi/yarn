# 04 · Who is who, and the claim graph

## Where we are

[Chapter 3](03-extraction.md) turned 288 chunks into 567 verified claims, each with an exact quote. But the claims are about *strings*: "Megaspeed", "Megaspeed International Pte. Ltd." and "MegaSpeed" are three different things to them, "Liaw" and "Yih-Shyan “Wally” Liaw" are two people, and "the indictment" means a different case in each article. There were 567 claim rows for only 235 distinct surface keys, and nothing connected them.

## What this chapter adds

**Entity resolution** turns 989 mentions into 103 entities. A **claim graph** in Neo4j then folds duplicate claims, attaches denials, derives each claim's status and source count, and draws **YARN** edges, the threads the board will show. Now one Cypher query can walk from Super Micro to Alice Huang.

```mermaid
flowchart LR
  X[(extractions.jsonl<br/>567 claims, 989 mentions)] --> N[normalise names]:::new
  N --> A[alias file<br/>exact match]:::new --> F[rapidfuzz ≥ 90<br/>same type]:::new --> L[LLM adjudication<br/>look-alike pairs]:::new
  L --> S[surname-only people]:::new --> C[legal cases<br/>by defendants]:::new
  C --> E[(entities.jsonl · 103<br/>resolution_log.jsonl)]:::new
  E --> B[build_graph<br/>fold claims · denials · derived fields]:::new
  B --> G[(Neo4j<br/>Entity · Claim · YARN)]:::new
  G --> Q[check_board.py<br/>19/20 expected edges]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### Entity resolution is the whole game

A knowledge graph is only as good as its node identity. Merge too little and the board shows five Megaspeeds with the evidence split between them. Merge too much and you libel someone: in this story the classic trap is **Alice Huang vs. Jensen Huang**, two different people with the same surname, linked by an admitted relationship *and* an intelligence allegation. A merge there would put the allegation on the wrong person. So the resolver is built as a ladder, cheapest and most certain rung first, with hard "never" rules on top.

**Normalisation** first. Lower-case; drop quoted nicknames (Shuwei “Sam” Shao → shuwei shao); "U.S." → "us"; drop possessives, a leading "the", and trailing corporate suffixes (Inc, Corp, Pte, Ltd, Sdn Bhd, LLC); for people, honorifics (PM, Rep.). "Megaspeed International Pte. Ltd." becomes `megaspeed international`.

Then the rungs, with real counts from `data/processed/resolution_log.jsonl`:

| Rung | Rule | Decisions |
|---|---|---|
| 1. Alias file | Exact normalised match against `aliases.yaml` (and 3 general aliases in `aliases_extra.yaml`), also trying the name without a leading country word | 218 merges |
| 2. Fuzzy | rapidfuzz `token_sort_ratio` ≥ 90, same type | 7 merges (Speedmatric → Speedmatrix 90.9; Department of Justice → US Department of Justice 93.3) |
| 3. LLM | Pairs that are look-alikes but not certain: one name's tokens a subset of the other's, or a ratio of 75–89 | 9 merges, 13 kept apart |
| 4. Surnames | "Liaw", "Huang": link if exactly one full-named person in the corpus has that surname, otherwise the LLM reads the passage | 54 unique links, 4 LLM links, 1 unresolved ("PM Wong") |
| 5. Cases | Generic case mentions are identified by their defendants | 9 cases |

**Hard blocks** come before any merge: a `never_merge_with` pair (Jensen/Alice Huang, Shuwei Shao/Shiwei Yang); two distinct alias-file entries (so SDNY can never fold into DOJ); two people who share only a surname (the given names must be ≥ 80 similar); and any DOJ **placeholder**.

### What the LLM was asked, and what it said

Each adjudication gets both names, their spellings, descriptors and two quotes, plus one sentence of domain guidance: *"A parent and its subsidiary or local unit are different entities; so are a ministry and an agency inside it."* The decisions read like an analyst's:

- **7Road vs. 7Road International: kept apart.** *"7Road is the Chinese parent company; 7Road International sounds like a separate international or overseas unit."*
- **FBI vs. FBI New York Field Office Counterintelligence Division: kept apart** (a unit within the FBI).
- **Commerce vs. Department of Commerce's BIS: kept apart**, but "Department of Commerce's Bureau of Industry and Security" → BIS: **merged**.
- **China's Ministry of State Security vs. Ministry of State Security: merged.**

The token-subset rule is what surfaces these pairs. "7road" ⊂ "7road international" scores only 42 on token_sort_ratio, so fuzzy matching alone would never ask. Every answer is cached by prompt hash in `data/cache/resolve/`, so reruns are free.

### Surnames: a bug worth telling

My first rule linked a bare surname to the one full-named person *in the same article* with that surname. It linked "Huang resigned on Thursday after 33 years" (The Next Web) to **Alice** Huang, because that article only names Alice in full. Jensen is "Huang" throughout. The graph promptly grew `Alice Huang -EXECUTIVE_OF-> Nvidia`. The fix: candidates are everyone in the *corpus* with that surname. If that's more than one, the LLM gets the passages around the mention and must name a candidate or say "unclear". All four "Huang" mentions now resolve to Jensen, each with a reason ("The passages describe Huang as Nvidia's CEO who testified at a hearing…"). The first version of that prompt passed only claim quotes, sometimes none, and the model correctly answered "unclear: no sentences were provided". Garbage in, honest "unclear" out.

### Legal cases are identified by their defendants

"The indictment" means the SDNY case in one article and the ALX complaint in another, so case names can't be resolved by string. A case *is* its defendants: two mentions that share a charged person are the same case. Mentions are keyed by (article, name), unioned through their resolved defendants, and named by their caption if any source gives one. The DOJ's own release does: *"United States v. Liaw, et al."* So six surface forms ("indictment", "the Indictment", "superseding indictment", …) across 23 mentions became one case with defendants Chang, Liaw, Shao and Sun. The ALX complaint (Geng, Yang) and Operation Gatekeeper (Hsu, Hao Global) stay separate. As §4.3 allows, the fixture's placeholder "SDNY superseding indictment" became the caption.

### The U.S. Manufacturer

DOJ documents never name Super Micro. They say "the U.S. Manufacturer", while the press says Super Micro. Merging the two would be easy, and wrong: the DOJ's sentences are `charged` evidence, so the merge would put a prosecutor's status on a company the prosecutor chose not to name. No sentence in our corpus states the identification. Placeholders stay separate entities, flagged `placeholder: true`. Super Micro's edges come only from sources that name it, at `reported`, which is exactly what the expected board asks for.

### Claims are nodes

A claim is a **node**, not an edge, because it needs things an edge can't have: several pieces of evidence, a status derived from them, and its own denials.

```
(:Claim {predicate, qualifier, value, status, n_sources, disputed, first_reported_at})
   -[:SUBJECT]-> (:Entity)    -[:OBJECT]-> (:Entity)
   -[:SUPPORTED_BY {quote, status, attributed_to, char_start, char_end}]-> (:Chunk)
   -[:DISPUTED_BY  {quote, attributed_to, …}]-> (:Chunk)
```

The **claim key** is (subject, predicate, object, qualifier, value), hashed into the id, so rebuilding gives the same ids. Building it is plain Python (`yarn/graph/claims.py`), testable without a database, then loaded with `UNWIND` batches:

- **Evidence dedupe:** a quote reached through two overlapping chunks is one piece of evidence (same article span). 567 extractions became 490 SUPPORTED_BY edges. When the two readings disagree on status and both passed verification, the stronger one stays. That fixed Ting-Wei Sun, whose guilty plea was `charged` in one chunk and `pleaded_guilty` in the next.
- **Denials** attach as DISPUTED_BY to every claim with the same subject, predicate and object (23 edges). A denial of something nobody in the corpus affirms becomes a claim with no support (2: Megaspeed "never a customer" of Super Micro, and one SUPPLIED). It's kept, but draws no yarn.
- **Derived fields:** `status` = the strongest SUPPORTED_BY status; `n_sources` = distinct outlets of original articles (syndicated copies are counted separately, in `n_outlets_incl_syndication`; 19 claims gain reach that way); `first_reported_at` = the earliest supporting article; `disputed` = has a denial or a **value conflict**.
- **Value conflicts** compare parsed amounts, not strings: "about $4.8bn" and "more than $4.8bn" agree; $4.8bn, $4.6bn, $3.2bn and $2bn conflict. That's the §4.4 Megaspeed-purchases conflict, flagged on all five figures. Liaw's "$2.5 billion" vs. "$510 million" diverted is flagged too. Those are two different scopes of one scheme, and the flag just tells the analyst to look.

**YARN** edges are the board's threads: one per (subject, predicate, object) with at least one supported claim, carrying the strongest status, the outlet count, `disputed`, and the claim ids behind it.

### Real numbers

| | |
|---|---|
| Mentions → entities | 989 → 103 (Gov 30, Person 29, Org 25, LegalCase 9, Location 8, Product 2) |
| Flagged generic bodies ("US authorities") / placeholders | 8 / 3 (the U.S. Manufacturer, Company-1, Broker-1) |
| Claims (keys) / evidence edges / denial edges | 155 / 490 / 23 |
| Disputed claims / value conflicts | 17 / 11 |
| Claims resting on a single outlet | 100 of 155 |
| YARN edges | 110: charged 33, confirmed_by_party 33, reported 28, alleged_by_officials 12, pleaded_guilty 3, admitted 1; 7 disputed |
| YARN edges by outlet count | 1: 60 · 2: 10 · 3: 11 · 4: 5 · ≥5: 24 |
| LLM calls (resolution) | 39 calls, 30k input / 6k output tokens, **$0.12** |

The best-sourced threads: Alice Huang EXECUTIVE_OF Megaspeed (28 outlets), Jensen Huang EXECUTIVE_OF Nvidia (15), Megaspeed CUSTOMER_OF Nvidia (15, disputed amounts), Alice Huang ALLEGED_INTELLIGENCE_ASSET_OF Chinese intelligence services (12, disputed).

### The acceptance check

`scripts/check_board.py` matches the 20 expected edges of §4.3 by canonical names, predicate and **exact** status (plus `disputed` and the qualifier where the fixture gives them):

```
OK   Jensen Huang -PERSONAL_RELATIONSHIP_WITH-> Alice Huang want admitted
OK   Alice Huang -ALLEGED_INTELLIGENCE_ASSET_OF-> Chinese intelligence services want alleged_by_officials disputed
OK   Shuwei Shao -CHARGED_IN-> United States v. Liaw, et al. want charged
OK   Ting-Wei Sun -PLEADED_GUILTY_IN-> United States v. Liaw, et al. want pleaded_guilty
OK   Yih-Shyan Liaw -BOARD_MEMBER_OF-> Super Micro Computer want reported former
…
MISS US Attorney's Office for the Southern District of New York -PART_OF-> US Department of Justice want reported | got None
 "board_recall_exact_status": "19/20 = 95%",
 "alice_ne_jensen": true,
 "shao_ne_yang": true,
 "sdny_not_merged_into_doj": true,
 "sdny_part_of_doj_edge": false,
```

The miss is honest: no sentence in the corpus *states* that SDNY is part of the DOJ. Everyone knows it, so no one writes it. The pipeline only draws what a source says, and adding the edge by hand would break the §4 rule that fixtures never enter the graph. The two entities are correctly kept apart, which is the part of the check that guards against a wrong merge. (The first run showed 17/20: the other two misses were my own bugs, the Sun dedupe and the MITI alias, plus a YAML bug in the spec's fixture. See below.)

The §7.6 query (Jensen Huang to Super Micro within 4 hops) returns two 2-hop paths through Nvidia: Jensen Huang EXECUTIVE_OF / BOARD_MEMBER_OF Nvidia, then Super Micro CUSTOMER_OF Nvidia. That last hop rests on one outlet. Al Jazeera's aside "Nvidia, which sells chips to Super Micro…" was extracted as `confirmed_by_party`, as if Nvidia had said it. It's true, but it's the outlet's statement, so it should be `reported`. The query works; the evidence under it deserves a skeptical click.

![One resolved entity: Shuwei Shao's card, aliases, descriptor and every claim that touches him, with their statuses](../img/entity-shao.png)

## How it's built

| File | What it does |
|---|---|
| `yarn/resolve/names.py` | `normalise`, `is_placeholder`, `surname_tokens` |
| `yarn/resolve/resolve.py` | The `Resolver`: clusters, union-find, the five rungs, blocks, the case grouping, cached LLM decisions; writes `entities.jsonl`, `mentions.jsonl`, `resolution_log.jsonl` |
| `yarn/graph/claims.py` | `build_graph` (claim keys, evidence dedupe, denials, derived fields, YARN, `parse_amount`) and `load_graph` (rebuilds Entity/Claim/YARN in Neo4j) |
| `data/aliases_extra.yaml` | Three general-knowledge aliases, kept apart from the spec's fixture |
| `scripts/check_board.py` | Phase 4 acceptance: expected board, identity checks, the §7.6 query |
| `scripts/phase4_report.py` | Every other number in this chapter |

**Union-find** (disjoint sets) does the merging. Each merge decision is `union(a, b)`, and `find(x)` returns a cluster's representative. Merges are transitive for free, which is why the blocks matter: they are checked *before* each union, so a chain like A~B, B~C can't silently join a never-merge pair through B.

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| Ladder: alias → fuzzy → LLM, blocks first | LLM for everything; embeddings clustering | Cheap and certain first; the LLM sees only 22 genuinely ambiguous pairs |
| Token-subset pairs go to the LLM | Fuzzy threshold only | "7Road" ⊂ "7Road International" scores 42; subsets are where parent/unit confusions hide |
| Cases identified by defendants | String-match "the indictment" | A case *is* its defendants; "indictment" means different cases in different articles |
| Placeholders never merged | U.S. Manufacturer = Super Micro | Would upgrade press inference to a prosecutor's `charged` claim |
| Corpus-wide surname candidates | Article-local uniqueness | The article-local rule made Alice Huang an Nvidia executive |
| Claims as nodes, YARN derived | Claims as edges | Evidence, denials and derived status need a node; the board needs simple edges |
| Rebuild Entity/Claim on load | Incremental MERGE | Resolution changes retire entities; ids are content hashes, so rebuilds are deterministic |
| `n_sources` = original outlets | Count syndicated copies | Five stations airing one wire story is one source |
| Conflicts on parsed amounts | Any differing value string | Strings flagged "about $4.8bn" vs "more than $4.8bn" |

## What went wrong

- **"Alice Huang EXECUTIVE_OF Nvidia."** The article-local surname rule, described above. I caught it by reading the evidence behind a suspicious hop on the running-question path, not from a metric. Board recall was already 95% with the bug in place, because the expected board doesn't contain the *absence* of a wrong edge. Lesson: acceptance tests measure recall; reading the graph catches false positives.
- **A plea that disappeared.** Ting-Wei Sun's guilty plea appeared in two overlapping chunks, judged `charged` in one and `pleaded_guilty` in the other. The evidence dedupe kept the first.
- **The spec's fixture had a YAML bug.** `{…, object: Malaysia Ministry of Investment, Trade and Industry, status: …}` is a flow mapping, so the comma ends the value at "Investment". The check was comparing against an entity that can't exist. Quoted, fixed and logged. My alias index had a matching blind spot: the canonical "Malaysia Ministry of …" never matched mentions that omit "Malaysia".
- **Value conflicts everywhere.** The literal rule ("different non-null values conflict") flagged Jensen Huang as disputed CEO because one source wrote "ceo and president" and another "president and chief executive" in the value field.
- **Shortest is not strongest.** The shortest Super Micro–Alice Huang path is two hops: *Super Micro INVESTIGATED_BY Singapore Police Force (1 source)* ← *Alice Huang INVESTIGATED_BY SPF*. Its first hop is an extraction misreading: MHA wrote that the SPF "sought information relating to Supermicro", which isn't Super Micro being investigated. Chapter 3's verifier checks that a quote exists, not that it entails the relation. Single-source edges are 60 of 110. Chapter 5 adds graph-aware ranking, and Chapter 7 must weight paths by status and sources, never by hop count alone.

## Try it

```bash
uv run pin resolve                    # 103 entities; LLM decisions cached
uv run pin load                       # corpus + BM25 + graph
uv run python scripts/check_board.py  # 19/20 = 95%, exit 0
uv run python scripts/phase4_report.py
uv run pytest tests/test_graph.py -q  # 7 passed (incl. the Neo4j acceptance test)
```

`pin resolve` and `pin load` print:

```
  entities: 103
   by_type: {'Organization': 25, 'Location': 8, 'Person': 29, 'GovernmentBody': 30, 'LegalCase': 9, 'Product': 2}
  mentions: 989
graph: {'entities': 103, 'claims': 155, 'yarn': 110, 'supported_by': 490, 'disputed_by': 23, ...}
```

In Neo4j Browser (http://localhost:7474), try the §7.6 query, or:

```cypher
MATCH (c:Claim {disputed: true})-[:SUBJECT]->(s), (c)-[:OBJECT]->(o)
OPTIONAL MATCH (c)-[d:DISPUTED_BY]->()
RETURN s.canonical_name, c.predicate, o.canonical_name, c.value, c.status, collect(d.attributed_to)
```

## The running question

*What links the Super Micro indictment to Alice Huang?* For the first time it's one query, and every hop carries its status and outlet count:

```cypher
MATCH p = (sm:Organization {canonical_name:'Super Micro Computer'})<-[:YARN {predicate:'BOARD_MEMBER_OF'}]-(l:Person)
          -[:YARN {predicate:'CHARGED_IN'}]->(c:LegalCase)<-[:YARN {predicate:'CHARGED_IN'}]-(s:Person)
          -[:YARN {predicate:'ACTED_FOR'}]->(m)<-[:YARN {predicate:'EXECUTIVE_OF'}]-(:Person {canonical_name:'Alice Huang'})
RETURN p
```

```
Yih-Shyan Liaw -BOARD_MEMBER_OF-> Super Micro Computer         (reported, 4 outlets, former)
Yih-Shyan Liaw -CHARGED_IN-> United States v. Liaw, et al.     (charged, 4)
Shuwei Shao    -CHARGED_IN-> United States v. Liaw, et al.     (charged, 5)
Shuwei Shao    -ACTED_FOR-> Megaspeed International            (charged, 5)
Alice Huang    -EXECUTIVE_OF-> Megaspeed International         (confirmed_by_party, 28, former)
```

Read aloud: a former Super Micro board member is charged in the same SDNY case as Shao. The indictment alleges Shao acted for Megaspeed, and Megaspeed's former CEO is Alice Huang (Singapore's own statement), whom US officials allege was a Chinese intelligence asset (12 outlets; disputed by Jensen Huang and Beijing). The link is *organisational and alleged*. Nothing in the corpus charges Alice Huang, and Super Micro says Megaspeed was never its customer (a denial with no affirming claim, kept as such).

But I had to *write* that pattern. Asked naively for the shortest path, the graph offers the misread single-source hop instead. Making the strong path the one that's found is the job of the next chapters.

## Interview drill

1. **How do you resolve entities without merging two different people?** *A ladder from cheap and certain to expensive and judgemental (aliases, fuzzy within type, LLM on ambiguous pairs), with hard blocks checked before every union: never-merge pairs, shared-surname-only, anonymised placeholders. Log every decision with its reason, and read the graph, not only the recall number.*
2. **Why are claims nodes and not edges?** *A claim has many pieces of evidence, each with its own quote, status and attribution, plus denials. Its status is derived from them. Edges can't hold a list of evidence relationships. The board's simple edges (YARN) are derived from claim nodes, not the other way round.*
3. **Should "the U.S. Manufacturer" be merged into Super Micro?** *Not by the resolver. The prosecutor chose not to name it, and merging would carry `charged` status onto an unnamed party. If a source states the identification, it belongs in the graph as its own sourced, `reported` claim, not as a silent merge.*
4. **Your acceptance test says 95%. Is the graph right?** *It says 19 of 20 expected edges exist with the exact status. It says nothing about wrong edges. I found "Alice Huang EXECUTIVE_OF Nvidia" by reading evidence on a path. A real eval needs precision too: sampled edges, judged against their quotes.*
5. **What breaks first at 100 times the data?** *The pairwise fuzzy pass is O(n²) per type. At 10k entities you need blocking (by first token, phonetic key or embedding neighbours) before comparing. LLM adjudication grows with ambiguous pairs, so cache and batch it. "Rebuild on load" stops being free, so you move to incremental resolution with stable ids and a merge or split history. And surname ambiguity explodes: "Chang" and "Huang" will each have dozens of candidates, so context-based linking becomes the default, not the fallback.*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Entity resolution | Deciding which mentions refer to the same real-world entity | 04 |
| Mention | One occurrence of an entity's name in a chunk | 04 |
| Canonical name | The single name an entity is shown under | 04 |
| Normalisation | Rewriting names to a comparable form (case, punctuation, suffixes) | 04 |
| Union-find | Data structure that merges sets and finds a set's representative | 04 |
| Blocking rule | A hard "never merge" condition checked before any merge | 04 |
| Placeholder | An anonymised party in a legal document (Company-1, the U.S. Manufacturer) | 04 |
| Claim key | (subject, predicate, object, qualifier, value): what makes two claims the same | 04 |
| YARN edge | Derived entity-to-entity edge the board draws, with strongest status and source count | 04 |
| n_sources | Distinct outlets supporting a claim, syndicated copies folded | 04 |
| Value conflict | Same claim with different reported amounts; flagged, not resolved | 04 |
| Denial-only claim | A claim disputed in the corpus but affirmed by no source in it | 04 |
