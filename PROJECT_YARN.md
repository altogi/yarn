# Project Yarn: full build spec for Claude Code

**Claude Code, read this first.** This message is the complete spec. You will build the whole project in one autonomous run, phase by phase, and write one book chapter per phase. Before anything else:

1. If `PROJECT_YARN.md` doesn't exist at the repo root, write this entire message to it, verbatim. It is the source of truth: re-read the relevant sections at the start of every phase.
2. Create `CLAUDE.md` (40 lines max): run and test commands as they come to exist, the rules in §2, and this line: "Spec: PROJECT_YARN.md. Progress: PROGRESS.md. Resume from the first unfinished phase."
3. Create `PROGRESS.md` with one checklist line per phase (§15) and an "Open gaps" section.
4. Check the prerequisites (§2.6). Then start Phase 0 and keep going to the end without waiting for me.

---

## 1. What we are building and why

Project Yarn is a local web app that reads a news story as a graph, like an investigator's corkboard with photos and headlines pinned up and joined by red yarn.

- **Centre:** a knowledge graph of entities (people, companies, agencies, legal cases) joined by sourced claims.
- **Left:** a list of headlines. Expanding one jumps to the part of the graph that article supports, highlights it, and shows a summary, an excerpt and the source.
- **Top:** search (keyword, semantic, hybrid) and question answering over the corpus, with an LLM interpreting the question and the results, plus an "Investigate" agent.

The case: Nvidia chips allegedly diverted to China via the Singapore company Megaspeed, the related Super Micro criminal case, and Nvidia CEO Jensen Huang's admitted relationship with former Megaspeed executive Alice Huang, whom US officials reportedly suspect of working for Chinese intelligence.

Why I'm building it: I have an interview next week for a Senior Data Scientist, Agentic Systems role at a company that sells sanctions, export-control and financial-crime risk intelligence. The job asks for production RAG and agentic systems; BM25, vector search, hybrid retrieval, reranking and retrieval evaluation; graph-aware retrieval, graph databases and knowledge graphs in search and agents; evaluation frameworks; APIs, Docker and CI/CD with GitHub Actions. This project is how I practise all of it, and the book you write is how I learn it.

Priorities, in order:

1. **I understand every part.** Prefer explicit code over frameworks wherever the mechanism is what I'm learning (BM25, RRF, entity resolution, the agent loop).
2. **Everything works end to end** by the end of the run.
3. **Polish.**

---

## 2. How to work

### 2.1 Run autonomously

- Build all phases in order (§15) without stopping for approval. Don't ask questions you can answer with a sensible default: decide, log it in `docs/DECISIONS.md` (date, phase, decision, alternatives, why) and keep going.
- Stop and ask me only if (a) a prerequisite is missing that you can't fix yourself, or (b) an action would be destructive outside this repo.
- If a phase's acceptance check fails, fix it before moving on. If something still can't pass after a serious attempt (for example, a site blocks fetching), record it under "Open gaps" in PROGRESS.md with the reason, and continue.
- A run this long will hit context limits. Keep PROGRESS.md current after every phase (status, what's next, open gaps) so a fresh session can resume from it.

### 2.2 Phase routine (every phase)

1. Re-read the spec sections the phase touches, and the previous chapter.
2. Build.
3. Write tests and run them; fix until green.
4. Run the phase's acceptance check (§15) and keep its real output for the chapter.
5. Write the chapter (§2.3).
6. Update README.md, PROGRESS.md and DECISIONS.md, then commit: `phase N: <title>`.

### 2.3 The book: one chapter per phase

Write `docs/book/NN-<slug>.md`. I'll read the chapters later, in order, so each one builds on the last and assumes I read it. Every chapter has these sections:

1. **Where we are.** One paragraph recapping what earlier chapters built, with links back to them.
2. **What this chapter adds.** The goal in two sentences, plus a Mermaid diagram of the system so far with the new parts marked.
3. **Concepts.** Explained from first principles, then with real numbers from OUR corpus. For example, Chapter 2 breaks one real BM25 score into its IDF, term-frequency and length-normalisation parts; Chapter 5 shows one query's ranks under BM25, dense and RRF side by side.
4. **How it's built.** Walk through the key code with short excerpts and file paths. Not every file.
5. **Design decisions.** Each with the alternatives you rejected and why (this mirrors DECISIONS.md).
6. **What went wrong.** Real bugs, surprises, failed attempts and fixes. Don't sanitise these; they are the best interview stories.
7. **Try it.** Exact commands to run and what they print.
8. **The running question.** At the end of every chapter, run the same question and show what the system can do so far: *"What links the Super Micro indictment to Alice Huang?"* In Chapter 2 that's a list of BM25 hits; by the end it's a cited, status-aware answer with the path highlighted on the board.
9. **Interview drill.** Five questions, easy to hard, with short model answers. One of them is always "what breaks first at 100 times the data?".

Also write `docs/book/00-overview.md` first: what the book covers, how to read it, and a glossary you add to in every chapter. At the end, write `docs/book/99-retrospective.md`: what you'd do differently, what production hardening would need, and how each part maps to the job description. Keep chapters to roughly 1,500–3,000 words, in plain English. Define every term the first time it appears and add it to the glossary.

### 2.4 Engineering rules

- Python 3.12 with uv, ruff and pytest. TypeScript for the frontend.
- No RAG or agent frameworks (no LangChain, LlamaIndex or similar). Use the Anthropic SDK, the neo4j driver and plain Python, so every mechanism is visible.
- Use the dependencies named in §6. If you need another, add it and log why in DECISIONS.md.
- Secrets go in `.env` (gitignored); commit `.env.example`. Never print or commit keys.
- Follow §5 (scope and sourcing) without exception.
- **The case facts in §4 are test fixtures and search seeds only.** Never write them into the graph directly. The graph is built only by the pipeline, from ingested sources.
- If something in this spec is wrong or out of date (an API changed, a library was archived), fix it sensibly, log it in DECISIONS.md and update PROJECT_YARN.md.

### 2.5 Cost and politeness

- Use prompt caching for the extraction system prompt, and cache extraction results on disk keyed by chunk hash so reruns cost nothing.
- Track LLM calls and tokens per phase and report them in each chapter.
- Don't fetch paywalled pages (§5). Respect robots.txt and send at most one request per second per host.

### 2.6 Prerequisites to check first

Docker running; Python 3.12 and uv; Node 20+; `ANTHROPIC_API_KEY` in `.env`; about 10 GB of free disk. If something is missing and you can't fix it, stop and tell me exactly what to do.

---

## 3. Product spec

### 3.1 Layout: one screen

| Area | Content | Behaviour |
|---|---|---|
| Top bar | Search box. Mode switch: Keyword (BM25), Semantic, Hybrid, Ask, Investigate. A "Retrieval debug" toggle. | Enter runs the selected mode. Results show in the drawer and light up on the board. |
| Left rail: headlines | Articles newest first: outlet, date, headline, and how many claims each contributes. Syndicated copies fold under one entry. | Click to expand inline: 3-sentence summary, key excerpts, source link, and raw text (local only). Expanding pans and zooms the board to the article's entities and highlights the yarn it supports; everything else dims to 15% opacity. |
| Centre: pinboard | Cork-textured background (CSS only, no image files). Cards pinned with a pushpin dot. | Click a card: the drawer shows its claims grouped by predicate, with sources. Click yarn: the drawer shows supporting and disputing quotes with outlet and date. Double-click a card to add its 1-hop neighbours. Drag to rearrange; positions persist in localStorage. |
| Right drawer: evidence | Article, card, yarn or answer view. | Every quote links to its article and highlights the sentence. |
| Bottom: timeline | Date slider from 2023-01-01 to today. | Dragging replays the story: the board shows only claims first reported on or before that date. |
| Ask mode | An answer with numbered citations. | Cited claims light up; the path used is drawn thicker. If the sources don't support an answer, it says so. |
| Investigate mode | The agent's steps, streamed. | Each entity or claim the agent touches pulses on the board. Ends with a brief, a confidence level and open questions. |
| Retrieval debug | Top 10 results with BM25 score and rank, dense score and rank, RRF score, rerank score, graph boost and final rank. | This is the panel I'll show in a technical interview. Make it clear and compact. |

### 3.2 Card styles (Cytoscape nodes)

| Entity type | Card |
|---|---|
| Person | Cream polaroid-style card with a **monogram of initials**. No photos of real people: never scrape or embed portraits. |
| Organization | White index card with a blue top rule. |
| GovernmentBody | Card with a red "stamp" border. |
| LegalCase | Grey newspaper-clipping card. |
| Location | Small map-pin card. |

Card titles use a typewriter-style font (for example "Special Elite"); the second line is a short descriptor.

> **Superseded (2026-12-18):** the corkboard styling in this section was replaced by the redesign logged in docs/DECISIONS.md ("UI · Redesign of the board"): typed, sized nodes on a dark canvas. The content rules are unchanged.

### 3.3 Yarn styles (Cytoscape edges)

- **Solid red:** the edge's strongest status is `charged`, `confirmed_by_party`, `admitted`, `pleaded_guilty` or `convicted`.
- **Dashed red:** the strongest status is `reported` or `alleged_by_officials`.
- **Dotted grey:** predicate `INVESTIGATED_BY`, because an investigation is not an accusation.
- **Width:** 1.5 + log2(n_sources).
- **Conflict badge:** a small black pin with "!" when the edge has any disputing evidence or conflicting values.
- **Hover:** predicate, status, number of sources.

---

## 4. The case (facts as of 2026-12-17)

Use these facts only for test fixtures, gold questions and search seeds (§2.4).

### 4.1 Timeline

| Date | What happened | Source |
|---|---|---|
| 2026-12-08 | SDNY unseals a superseding indictment: Shuwei "Sam" Shao is charged alongside ex-Super Micro figures Wally Liaw and Steven Chang with diverting Nvidia servers to China on behalf of Megaspeed and others. Consultant Willy Sun has pleaded guilty. Shao and Chang are fugitives; Liaw awaits trial. | Al Jazeera, WJLA, CBS Austin |
| Early Dec 2026 | Huang testifies to Congress behind closed doors; he says he believes computers containing Nvidia chips are being smuggled, but not shipped by Nvidia. | NBC Montana |
| 2026-11-23 | Nvidia's board unanimously reinstates Huang, six days after ruling it out. Its independent investigation continues. | VentureBeat, The Next Web |
| 2026-11-17 | Board chair Harvey Jones says the board does not intend to reinstate Huang. | VentureBeat |
| 2026-11-16 | Commerce and DOJ issue a joint statement: the Megaspeed probe began in 2024 and DOJ leads the criminal case. It draws no conclusion on charges or on Nvidia's liability. | SCMP, XenoSpectrum |
| Nov 2026 | Malaysia's trade ministry (MITI) checks whether AI chips imported by Speedmatrix, Megaspeed's Malaysian unit, were re-exported. | The Next Web |
| 2026-11-12 | Huang resigns; CFO Colette Kress becomes interim CEO. Singapore's MHA says six more people are under investigation. | VentureBeat, XenoSpectrum |
| 2026-11-08 | Huang admits infidelity in a staff memo. The board opens an independent probe into whether he was targeted by foreign intelligence. | Al Jazeera |
| 2026-10-31 | Singapore's MHA denies having investigated Alice Huang's alleged intelligence ties or her relationship with Huang. | eeNews Europe |
| 2026-10-29 | The NYT reports that US officials concluded Alice Huang (also reported as Huang Le), a former Megaspeed executive, was a Chinese intelligence asset close to Huang. Huang calls it groundless speculation; China rejects it. | DCD, eeNews Europe |
| Mar 2026 | SDNY first charges Liaw, Chang and Sun in the Super Micro server-diversion scheme. | CBS Austin |
| Oct 2025 | The NYT reports that Megaspeed's Malaysian unit bought nearly $2bn of Nvidia chips. Sen. Cotton writes to Commerce Secretary Lutnick on Oct 13. | Sen. Cotton letter, Igor'sLAB |
| 2025-08-30 | Alice Huang leaves Megaspeed, according to the company. | XenoSpectrum |
| 2025-06-24 | BIS runs a post-shipment check at Megaspeed; Singapore police interview then-CEO Alice Huang the same day. | XenoSpectrum |
| Jun 2025 | Nvidia adds Megaspeed to its list of customers it won't sell to. | XenoSpectrum |
| Feb 2025 | Singapore police and customs open a probe into suspected false declarations in server purchases. | XenoSpectrum |
| 2024 | Commerce opens an export-control investigation into Megaspeed. | SCMP |
| 2023 | Megaspeed is set up in Singapore after splitting from a Chinese gaming company. | Igor'sLAB |

Related cases to ingest for contrast (not linked to Megaspeed): Chuan Geng and Shiwei Yang of ALX Solutions, charged over H100 exports via Singapore and Malaysia; DOJ's "Operation Gatekeeper"; and the English, Kelly and Zheng smuggling case (2026). URLs are in §16.

### 4.2 Aliases: write to `data/fixtures/aliases.yaml`

```yaml
- canonical: Jensen Huang
  type: Person
  aliases: [Jen-Hsun Huang]
  never_merge_with: [Alice Huang]
  descriptor: Nvidia co-founder and CEO
- canonical: Alice Huang
  type: Person
  aliases: [Huang Le]
  never_merge_with: [Jensen Huang]
  descriptor: Former Megaspeed executive
- canonical: Megaspeed International
  type: Organization
  aliases: [Megaspeed, MegaSpeed]
  descriptor: Singapore-based cloud and data-centre firm
- canonical: Speedmatrix
  type: Organization
  aliases: []
  descriptor: Megaspeed's Malaysian unit. A SUBSIDIARY_OF Megaspeed, not an alias.
- canonical: Nvidia
  type: Organization
  aliases: [NVIDIA, Nvidia Corp, NVIDIA Corporation]
- canonical: Super Micro Computer
  type: Organization
  aliases: [Super Micro, Supermicro, "Super Micro Computer, Inc.", SMCI]
- canonical: Yih-Shyan Liaw
  type: Person
  aliases: [Wally Liaw]
  descriptor: Former Super Micro board member
- canonical: Ruei-Tsang Chang
  type: Person
  aliases: [Steven Chang]
  descriptor: Former general manager, Super Micro's Taiwan office
- canonical: Shuwei Shao
  type: Person
  aliases: [Sam Shao]
  never_merge_with: [Shiwei Yang]
  descriptor: Chinese electronics executive
- canonical: Shiwei Yang
  type: Person
  aliases: []
  never_merge_with: [Shuwei Shao]
  descriptor: Charged in the separate ALX Solutions case
- canonical: Ting-Wei Sun
  type: Person
  aliases: [Willy Sun]
  descriptor: Third-party consultant
- canonical: Colette Kress
  type: Person
  descriptor: Nvidia CFO; interim CEO from Nov 12 to Nov 23, 2026
- canonical: Harvey C. Jones
  type: Person
  aliases: [Harvey Jones]
  descriptor: Nvidia board chair
- canonical: US Department of Justice
  type: GovernmentBody
  aliases: [DOJ, Justice Department]
- canonical: US Attorney's Office for the Southern District of New York
  type: GovernmentBody
  aliases: [SDNY]
  descriptor: PART_OF the US Department of Justice. Not an alias of DOJ.
- canonical: US Department of Commerce
  type: GovernmentBody
  aliases: [Commerce Department]
- canonical: Bureau of Industry and Security
  type: GovernmentBody
  aliases: [BIS]
  descriptor: PART_OF the US Department of Commerce
- canonical: Singapore Ministry of Home Affairs
  type: GovernmentBody
  aliases: [MHA]
- canonical: Malaysia Ministry of Investment, Trade and Industry
  type: GovernmentBody
  aliases: [MITI]
- canonical: Chinese intelligence services
  type: GovernmentBody
  aliases: [Chinese intelligence]
  descriptor: Object of the alleged-asset claim. Do not alias "Beijing" or "China" to it; those are Locations or the state in general.
```

### 4.3 Expected board: write to `data/fixtures/expected_board.yaml`

The pipeline must rebuild these edges from the sources. This is the acceptance test for Phase 4 (§15).

```yaml
- {subject: Jensen Huang, predicate: EXECUTIVE_OF, object: Nvidia, status: confirmed_by_party}
- {subject: Jensen Huang, predicate: PERSONAL_RELATIONSHIP_WITH, object: Alice Huang, status: admitted}
- {subject: Alice Huang, predicate: EXECUTIVE_OF, object: Megaspeed International, status: confirmed_by_party, qualifier: former}
- {subject: Alice Huang, predicate: ALLEGED_INTELLIGENCE_ASSET_OF, object: Chinese intelligence services, status: alleged_by_officials, disputed: true}
- {subject: Speedmatrix, predicate: SUBSIDIARY_OF, object: Megaspeed International, status: reported}
- {subject: Megaspeed International, predicate: CUSTOMER_OF, object: Nvidia, status: confirmed_by_party}
- {subject: Megaspeed International, predicate: OPERATES_IN, object: Malaysia, status: reported}
- {subject: Megaspeed International, predicate: OPERATES_IN, object: Indonesia, status: reported}
- {subject: Shuwei Shao, predicate: ACTED_FOR, object: Megaspeed International, status: charged}
- {subject: Shuwei Shao, predicate: DIVERTED_TO, object: China, status: charged}
- {subject: Shuwei Shao, predicate: CHARGED_IN, object: SDNY superseding indictment, status: charged}
- {subject: Yih-Shyan Liaw, predicate: CHARGED_IN, object: SDNY superseding indictment, status: charged}
- {subject: Ruei-Tsang Chang, predicate: CHARGED_IN, object: SDNY superseding indictment, status: charged}
- {subject: Ting-Wei Sun, predicate: PLEADED_GUILTY_IN, object: SDNY superseding indictment, status: pleaded_guilty}
- {subject: Yih-Shyan Liaw, predicate: BOARD_MEMBER_OF, object: Super Micro Computer, status: reported, qualifier: former}
- {subject: Ruei-Tsang Chang, predicate: EXECUTIVE_OF, object: Super Micro Computer, status: reported, qualifier: former}
- {subject: Megaspeed International, predicate: INVESTIGATED_BY, object: US Department of Commerce, status: confirmed_by_party}
- {subject: Megaspeed International, predicate: INVESTIGATED_BY, object: US Department of Justice, status: confirmed_by_party}
- {subject: Speedmatrix, predicate: INVESTIGATED_BY, object: Malaysia Ministry of Investment, Trade and Industry, status: confirmed_by_party}
- {subject: US Attorney's Office for the Southern District of New York, predicate: PART_OF, object: US Department of Justice, status: reported}
```

The LegalCase canonical name "SDNY superseding indictment" is a placeholder. If a primary source gives the case caption, use it and update the fixture.

### 4.4 Conflicts Yarn must keep, not resolve

- **Megaspeed's purchases.** More than $4.8bn over two years (NYT, as reported by The Next Web and Al Jazeera); about $4.6bn and 136,000 units in Malaysian and Indonesian customs data (Bloomberg, as reported by others); nearly $2bn for the Malaysian unit (NYT, Oct 2025). Store each figure as its own claim with its source; show a conflict badge.
- **Did Singapore investigate Alice Huang?** Police interviewed her in June 2025 in a false-declaration probe; MHA later denied investigating her alleged intelligence ties; MHA also says six other people are under investigation. These are different claims. Don't collapse them.
- **Was Alice Huang an intelligence asset?** Alleged by US officials (per the NYT); called groundless speculation by Jensen Huang; rejected by China. No public evidence settles it.

---

## 5. Scope and sourcing rules

- **Every fact has a source.** Each claim links to the exact sentence that supports it, with outlet and date.
- **Status is explicit and never upgraded.** Reported, alleged by officials, charged, pleaded guilty and convicted are different statuses. An indictment is an allegation; defendants are presumed innocent.
- **Attribution is kept.** "The NYT reports that US officials concluded X" becomes a claim alleged by US officials and reported by the NYT, not a fact about X.
- **Denials are first-class.** Statements by Nvidia, Megaspeed, Huang, China and Singapore's MHA attach as disputing evidence to the claim they dispute.
- **Scope is the export-control and intelligence story.** Leave out personal-life details that don't bear on it, such as reports of other relationships, and any personal data beyond the reporting: no addresses, family details or social profiles, and no enrichment of private people from other sources.
- **The Huang–Huang relationship is in scope** because he admitted it publicly and it is central to the national-security question. Model it once, as admitted.
- **No photos of real people.** Person cards use monograms.
- **Source quality.** Prefer primary documents (government releases, court filings) and established outlets. Skip content farms and AI-generated aggregators. Keep an allowlist and a blocklist of domains in `data/seed_sources.yaml` and apply them to discovery results.
- **Copyright.** Full article text stays on this machine for processing. The UI shows a summary, a short excerpt and the link. If the repo is ever made public, it ships only URLs, extracted claims and public-domain US government documents.
- **Paywalls.** For NYT, FT and Bloomberg, store headline, outlet, date and URL only; take the text from open coverage and primary sources.

---

## 6. Architecture and stack

### 6.1 Flow

```
OFFLINE  sources -> fetch, clean, dedupe, chunk -> LLM extraction -> verify quotes -> resolve entities -> load
STORES   Neo4j (Article, Chunk, Entity, Claim, YARN; vector + full-text indexes)  +  our BM25 index on disk
ONLINE   React pinboard <-> FastAPI -> retrieval (BM25 + dense -> RRF -> rerank -> graph expansion) -> LLM answer or agent
EVAL     gold set -> pin eval -> metrics table -> CI gate (GitHub Actions)
```

### 6.2 Stack

| Layer | Choice | Notes |
|---|---|---|
| Backend | Python 3.12, FastAPI, uvicorn, uv | |
| Graph database | Neo4j 5 Community in Docker | Cypher, native vector and full-text indexes. Don't use Kuzu: its repo was archived in Oct 2025. |
| Keyword search | Our own BM25; `bm25s` as a reference implementation; Neo4j full-text (Lucene) as a third comparison | |
| Embeddings | `sentence-transformers` with `BAAI/bge-small-en-v1.5` (384 dimensions) | Configurable via `EMBED_MODEL` |
| Reranker | `sentence-transformers` CrossEncoder with `BAAI/bge-reranker-base` | Configurable via `RERANK_MODEL` |
| LLM | Anthropic API. `EXTRACT_MODEL=claude-sonnet-5-5` for extraction and summaries; `REASON_MODEL=claude-opus-5-5` for Ask, Investigate and judging | Both set in `.env` |
| Ingest | `httpx`, `trafilatura`, GDELT DOC 2.0 API for discovery | Check GDELT's current docs for the endpoint |
| Text utilities | `rapidfuzz` (fuzzy matching), `PyStemmer` (stemming variant), `pyyaml` | |
| Graph extras | `python-igraph` and `leidenalg` (Phase 10 only) | |
| Frontend | React, Vite, TypeScript, Cytoscape.js, `cytoscape-fcose` | |
| Ops | docker compose (neo4j, api, web); GitHub Actions; ruff; pytest; Playwright (one UI smoke test) | |

### 6.3 Repo layout

```
project-yarn/
  PROJECT_YARN.md  CLAUDE.md  PROGRESS.md  README.md
  docker-compose.yml  .env.example  pyproject.toml
  data/seed_sources.yaml
  data/fixtures/aliases.yaml  data/fixtures/expected_board.yaml
  data/raw/  data/processed/  data/cache/          # gitignored
  yarn/ingest/  yarn/extract/  yarn/resolve/  yarn/graph/
  yarn/retrieval/  bm25.py  dense.py  fuse.py  rerank.py  graph_expand.py
  yarn/answer/  yarn/agent/  yarn/api/  yarn/cli.py
  web/                                            # React app
  eval/gold.yaml  eval/run_eval.py  eval/baseline.json  eval/results/
  tests/
  docs/book/  docs/DECISIONS.md
  .github/workflows/ci.yml
```

### 6.4 CLI

Name the CLI `pin`, not `yarn` (which clashes with the JavaScript package manager).

| Command | Does |
|---|---|
| `pin ingest [--discover]` | Fetch seed sources (plus GDELT discovery with the flag), clean, dedupe, chunk |
| `pin extract [--limit N]` | LLM extraction with verification; cached by chunk hash |
| `pin resolve` | Entity resolution |
| `pin load` | Write to Neo4j, rebuild YARN edges, refresh indexes |
| `pin search "q" --mode bm25\|dense\|hybrid\|hybrid_rerank\|graph [--debug]` | Search chunks |
| `pin ask "q"` | Graph-aware answer with citations |
| `pin investigate "task"` | Run the agent |
| `pin label [qid]` | Review or edit gold-set relevance labels |
| `pin eval [--retrieval-only] [--configs ...]` | Print the metrics table |

### 6.5 Environment

`.env.example`: `ANTHROPIC_API_KEY`, `EXTRACT_MODEL`, `REASON_MODEL`, `NEO4J_URI=bolt://localhost:7687`, `NEO4J_USER=neo4j`, `NEO4J_PASSWORD`, `EMBED_MODEL`, `RERANK_MODEL`.

docker compose: `neo4j:5-community` (ports 7474 and 7687, named volume, auth from env), `api` (FastAPI), `web` (Vite build served by nginx). Mount a volume for the Hugging Face model cache.

---

## 7. Data model

Claims are nodes, not edges, so one proposition can carry many pieces of evidence, a status, and its own denials. Evidence lives on the edges from a claim to the chunks that support or dispute it.

### 7.1 Nodes

| Label | Properties |
|---|---|
| `Article` | id, url, canonical_url, outlet, title, published_at, summary, paywalled, tier (primary, major, trade, other), syndicated_from |
| `Chunk` | id, article_id, position, text, char_start, char_end, embedding |
| `Entity` plus one of `Person`, `Organization`, `GovernmentBody`, `Location`, `Product`, `LegalCase` | id, canonical_name, aliases, descriptor |
| `Claim` | id, predicate, qualifier, value, status (derived), first_reported_at (derived), n_sources (derived), disputed (derived) |

A claim's key is (subject, predicate, object, qualifier, value). Two claims with the same subject, predicate and object but different non-null values are in conflict: set `disputed` on both.

### 7.2 Relationships

| Relationship | Meaning |
|---|---|
| `(Chunk)-[:PART_OF]->(Article)` | Where a chunk comes from |
| `(Chunk)-[:MENTIONS {surface_form}]->(Entity)` | Entity-linking output |
| `(Claim)-[:SUBJECT]->(Entity)`, `(Claim)-[:OBJECT]->(Entity)` | What the claim is about |
| `(Claim)-[:SUPPORTED_BY {quote, status, attributed_to, char_start, char_end}]->(Chunk)` | One piece of evidence |
| `(Claim)-[:DISPUTED_BY {quote, attributed_to, char_start, char_end}]->(Chunk)` | A denial or contradiction |
| `(Entity)-[:YARN {predicate, status, n_sources, disputed, claim_ids, first_reported_at}]->(Entity)` | The derived edge the board draws |

### 7.3 Predicates (14; add one only when extraction keeps failing to fit)

| Predicate | Meaning |
|---|---|
| EXECUTIVE_OF | Person holds or held an executive role (qualifier "former" when past) |
| BOARD_MEMBER_OF | Person sits or sat on a board |
| SUBSIDIARY_OF | Organization is a unit of another |
| PART_OF | Government body is part of another |
| CUSTOMER_OF | Organization buys from another |
| SUPPLIED | Organization supplied goods to another |
| ACTED_FOR | Person or company acted on behalf of another in the scheme |
| DIVERTED_TO | Goods allegedly diverted to a destination |
| OPERATES_IN | Organization operates facilities in a location |
| INVESTIGATED_BY | Entity is under investigation by a body |
| CHARGED_IN | Person is a defendant in a legal case |
| PLEADED_GUILTY_IN | Person pleaded guilty in a legal case |
| ALLEGED_INTELLIGENCE_ASSET_OF | Person is alleged to work for an intelligence service |
| PERSONAL_RELATIONSHIP_WITH | Personal relationship, in scope only per §5 |

### 7.4 Statuses (ranked weakest to strongest)

| Rank | Status | Use when |
|---|---|---|
| 1 | reported | An outlet states it without official attribution |
| 2 | alleged_by_officials | Attributed to officials or agencies (named or anonymous), no charge |
| 3 | charged | In a complaint or indictment |
| 4 | confirmed_by_party | An involved party states it about itself (company statement, agency statement about its own probe) |
| 5 | admitted | A person publicly acknowledges it about themselves |
| 6 | pleaded_guilty | A guilty plea |
| 7 | convicted | A conviction |

A claim's `status` is the highest rank among its SUPPORTED_BY edges. YARN edges take the highest status among their claims. `n_sources` counts distinct outlets after syndicated copies are folded.

### 7.5 Constraints and indexes

```cypher
CREATE CONSTRAINT article_id IF NOT EXISTS FOR (a:Article) REQUIRE a.id IS UNIQUE;
CREATE CONSTRAINT chunk_id   IF NOT EXISTS FOR (c:Chunk)   REQUIRE c.id IS UNIQUE;
CREATE CONSTRAINT entity_id  IF NOT EXISTS FOR (e:Entity)  REQUIRE e.id IS UNIQUE;
CREATE CONSTRAINT claim_id   IF NOT EXISTS FOR (c:Claim)   REQUIRE c.id IS UNIQUE;
CREATE FULLTEXT INDEX chunk_text IF NOT EXISTS FOR (c:Chunk) ON EACH [c.text];
CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS FOR (c:Chunk) ON c.embedding
  OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}};
```

### 7.6 Example query

```cypher
// How is Jensen Huang connected to Super Micro, and how strong is each hop?
MATCH p = allShortestPaths(
  (a:Person {canonical_name: 'Jensen Huang'})-[:YARN*..4]-(b:Organization {canonical_name: 'Super Micro Computer'}))
RETURN [r IN relationships(p) | r.predicate + ' (' + r.status + ', ' + toString(r.n_sources) + ' sources)'] AS hops
```

---

## 8. Ingestion and extraction

Aim for 60–100 articles plus 8–10 primary documents: enough to make retrieval interesting, small enough to label.

1. **Discover.** Start from `data/seed_sources.yaml` (§16). With `--discover`, query the GDELT DOC 2.0 API for "Megaspeed", "Speedmatrix", "Alice Huang Nvidia", "Super Micro smuggling" and "Nvidia chips smuggling" from 2025-10-01 to today, then apply the domain allowlist and blocklist. Also try to locate the primary documents listed in §16 with web search; list any you can't reach under "Open gaps".
2. **Deduplicate.** Canonicalise URLs (strip tracking parameters and AMP suffixes). Then fold near-duplicates: same day ±2 and Jaccard similarity of 5-word shingles ≥ 0.6. Keep the earliest as the original and set `syndicated_from` on the copies. The seed list deliberately includes one wire story syndicated four times and one AP story syndicated four times: the test must fold each group into one.
3. **Fetch and clean.** `httpx` plus `trafilatura`. Store raw HTML and clean text under `data/raw/`. Paywalled sources store metadata only.
4. **Chunk.** Split by paragraph into chunks of about 250–400 tokens, with one paragraph of overlap. Keep character offsets into the clean text.
5. **Extract.** One call per chunk with `EXTRACT_MODEL`, the tool below with `strict: true` and `tool_choice: auto` plus a prompt rule to always call it (forced `tool_choice` returns 400 on claude-sonnet-5-5; see DECISIONS.md), system prompt cached. The prompt holds: the predicate table (§7.3), the status table (§7.4), the rules below, and three worked examples you write from real chunks in our corpus.

   ```json
   {
     "name": "record_extraction",
     "description": "Record entities and claims stated in this chunk.",
     "input_schema": {
       "type": "object",
       "properties": {
         "entities": {"type": "array", "items": {"type": "object", "properties": {
           "surface":    {"type": "string"},
           "type":       {"enum": ["Person", "Organization", "GovernmentBody", "Location", "Product", "LegalCase"]},
           "descriptor": {"type": "string"}
         }, "required": ["surface", "type"]}},
         "claims": {"type": "array", "items": {"type": "object", "properties": {
           "subject":       {"type": "string"},
           "predicate":     {"enum": ["EXECUTIVE_OF", "BOARD_MEMBER_OF", "SUBSIDIARY_OF", "PART_OF", "CUSTOMER_OF", "SUPPLIED", "ACTED_FOR", "DIVERTED_TO", "OPERATES_IN", "INVESTIGATED_BY", "CHARGED_IN", "PLEADED_GUILTY_IN", "ALLEGED_INTELLIGENCE_ASSET_OF", "PERSONAL_RELATIONSHIP_WITH"]},
           "object":        {"type": "string"},
           "polarity":      {"enum": ["affirms", "denies"]},
           "status":        {"enum": ["reported", "alleged_by_officials", "charged", "confirmed_by_party", "admitted", "pleaded_guilty", "convicted"]},
           "attributed_to": {"type": ["string", "null"]},
           "qualifier":     {"type": ["string", "null"]},
           "value":         {"type": ["string", "null"]},
           "event_date":    {"type": ["string", "null"], "description": "YYYY-MM-DD or YYYY-MM if the text dates the fact"},
           "quote":         {"type": "string", "description": "Exact substring of the chunk, 300 characters max"}
         }, "required": ["subject", "predicate", "object", "polarity", "status", "quote"]}}
       },
       "required": ["entities", "claims"]
     }
   }
   ```

   Extraction rules for the prompt:
   - Subjects and objects must be surface forms listed in `entities`.
   - Extract only what the chunk states. Never infer a relationship the text doesn't make.
   - Status by wording: an indictment, complaint or prosecutor's statement means `charged`; "officials believe/concluded/suspect" means `alleged_by_officials`; a party describing itself means `confirmed_by_party` or `admitted`; a bare outlet assertion means `reported`.
   - A denial ("X called the claims groundless") is a claim with `polarity: denies` and `attributed_to` set to the denier.
   - Skip opinion, analysis and speculation.

6. **Verify.** Drop a claim if its quote isn't an exact substring of the chunk (after whitespace normalisation), its subject or object isn't in `entities`, or its status outruns the wording (for example `charged` with no charging language in the quote). Log every drop with the reason to `data/processed/rejected_claims.jsonl`; report counts by reason in the chapter.
7. **Resolve.** Normalise names: case, punctuation, quoted nicknames, corporate suffixes (Inc, Corp, Pte Ltd, Sdn Bhd). Then match in this order: exact alias from `aliases.yaml`; rapidfuzz `token_sort_ratio` ≥ 90 within the same type; for remaining candidate pairs, ask `EXTRACT_MODEL` to adjudicate with both contexts. Never merge across a `never_merge_with` pair, and never merge two people who share only a surname. Log every decision to `data/processed/resolution_log.jsonl`.
8. **Load.** MERGE everything into Neo4j idempotently (ids are content hashes). Affirming claims become SUPPORTED_BY edges; denials become DISPUTED_BY edges on the matching claim (same subject, predicate and object). Then recompute derived claim fields and rebuild YARN edges, embeddings and the BM25 index.

---

## 9. Retrieval

Five retrievers behind one interface, each switchable so the eval can measure what it adds.

### 9.1 BM25, written from scratch

```latex
\mathrm{score}(D,Q)=\sum_{q\in Q}\mathrm{IDF}(q)\cdot\frac{f(q,D)\,(k_1+1)}{f(q,D)+k_1\left(1-b+b\,\frac{|D|}{\mathrm{avgdl}}\right)}
\qquad
\mathrm{IDF}(q)=\ln\left(1+\frac{N-n(q)+0.5}{n(q)+0.5}\right)
```

- k1 = 1.2, b = 0.75 to start; sweep both on the gold set in Phase 5.
- Tokeniser: lowercase; keep alphanumeric tokens whole so H100, H20 and B200 survive; small English stopword list. Build two variants, with and without stemming (PyStemmer), and compare them.
- This IDF is Lucene's form, so test against `bm25s` with `method="lucene"` and the same tokens: top-10 rankings must match on 10 queries.
- Persist the index under `data/processed/bm25/`.

### 9.2 Dense

Embed chunks with `EMBED_MODEL`, store vectors in the Neo4j vector index, take the top 50 by cosine. For bge models, prefix queries with the model's recommended retrieval instruction and log the effect in the chapter.

### 9.3 Hybrid

Reciprocal Rank Fusion over BM25 and dense: score(d) = Σ 1 / (60 + rank(d)) across the lists. RRF needs no score normalisation, which is why it's the default; the chapter should show why weighted score fusion would need calibration.

### 9.4 Rerank

Cross-encoder over the fused top 50; keep the top 10.

### 9.5 Graph-aware step

1. Link entities in the query using the alias table and rapidfuzz.
2. Pull their 1–2 hop YARN neighbourhood, filtered by a minimum status.
3. Boost: final = sigmoid(rerank_score) + λ × graph_boost, where graph_boost is 1 for a chunk that supports a claim inside the subgraph and 0.5 for a chunk that mentions a neighbour. Start λ at 0.2 and tune it on the gold set.
4. For "how is X connected to Y" questions, run the path query (§7.6) and add the path's evidence chunks to the context.

### 9.6 Answering

`REASON_MODEL` receives context blocks like:

```
[C12] <chunk text> (Al Jazeera, 2026-12-08)
[K7]  Shuwei Shao ACTED_FOR Megaspeed International (charged; 3 sources)
```

Rules: every sentence cites at least one [C..] or [K..] id; keep status language ("alleged", "charged", "admitted"); never state an allegation as fact; if the context doesn't support an answer, abstain and say what's missing. Return JSON: `{answer_markdown, citations: [ids], used_claim_ids, path: [edge ids], abstained}`.

---

## 10. API contract (FastAPI)

| Method and path | Returns |
|---|---|
| `GET /health` | Status of Neo4j, indexes and models |
| `GET /articles?from=&to=` | Headline list with claim counts and syndicated copies |
| `GET /articles/{id}` | Summary, excerpts, url, entity_ids, claim_ids, raw text (local only) |
| `GET /graph?as_of=YYYY-MM-DD&min_status=` | `{nodes, edges}` for Cytoscape, edges from YARN |
| `GET /entities/{id}` | Entity with claims grouped by predicate |
| `GET /edges/{id}/evidence` | Supporting and disputing quotes with outlet, date and article id |
| `GET /search?q=&mode=&k=10&debug=true` | Results; with debug, per result: bm25 score and rank, dense score and rank, rrf score, rerank score, graph boost, final rank |
| `POST /ask` `{question}` | The JSON from §9.6 plus the subgraph's node and edge ids |
| `POST /investigate` `{task}` | Server-sent events, as in §13 |

---

## 11. Frontend notes

- Cytoscape.js with the fcose layout; node and edge styles from §3.2 and §3.3.
- Highlighting: add a `dim` class (opacity 0.15) to everything, remove it from the target elements, then `cy.animate({fit: {eles, padding: 80}})`.
- The timeline slider refetches `/graph?as_of=` with a debounce.
- Investigate mode consumes server-sent events; each `tool_result` that names entities or claims pulses those elements for one second.
- Keep the UI compact enough to show on a laptop screen in an interview. Include a light and a dark theme.

---

## 12. Evaluation

### 12.1 Gold set: write to `eval/gold.yaml`

> **Extended (2026-12-22):** `eval/gold.yaml` now holds 60 questions. The 30 below are the original set; q31 to q60 were added on the 164-headline corpus in the same six kinds and proportions (docs/DECISIONS.md, "Gold set doubled to 60 questions").

Thirty questions: six types. The `expect` notes come from §4; after ingestion, drop or edit any question whose answer isn't in the corpus, and log the change.

```yaml
- {id: q01, type: exact_entity, question: "Speedmatrix re-export investigation", expect: "Malaysia's MITI is checking whether chips imported by Speedmatrix were re-exported."}
- {id: q02, type: exact_entity, question: "Shuwei Shao superseding indictment", expect: "SDNY charged Shao on 2026-12-08 alongside Liaw and Chang; Shao is a fugitive."}
- {id: q03, type: exact_entity, question: "Megaspeed post-shipment verification June 2025", expect: "BIS visit on 2025-06-24; Singapore police interviewed then-CEO Alice Huang the same day."}
- {id: q04, type: exact_entity, question: "Operation Gatekeeper Nvidia GPUs seized", expect: "DOJ operation; more than $50M in Nvidia technology and cash seized; not linked to Megaspeed."}
- {id: q05, type: exact_entity, question: "ALX Solutions H100 exports", expect: "Chuan Geng and Shiwei Yang charged over H100 exports via Singapore and Malaysia."}
- {id: q06, type: exact_entity, question: "Huang Le", expect: "Alias of Alice Huang, former Megaspeed executive."}
- {id: q07, type: paraphrase, question: "Why was the Singapore cloud company not a direct customer of the server maker, according to prosecutors?", expect: "Per the charges, a consultant said Megaspeed could not pass Super Micro's compliance processes."}
- {id: q08, type: paraphrase, question: "Which Southeast Asian trade ministry is checking whether imported AI chips were shipped onward?", expect: "Malaysia's MITI, about Speedmatrix."}
- {id: q09, type: paraphrase, question: "Why did the chipmaker's chief executive step down in November 2026?", expect: "Resigned Nov 12 after admitting an affair with Alice Huang, who is alleged to be a Chinese intelligence asset."}
- {id: q10, type: paraphrase, question: "When did American authorities first start looking into the Singapore cloud firm?", expect: "Commerce opened its investigation in 2024."}
- {id: q11, type: paraphrase, question: "What did Singapore's government say about probing the executive's alleged spy ties?", expect: "MHA said on Oct 31, 2026 that it had not investigated her alleged intelligence ties or her relationship with Huang."}
- {id: q12, type: paraphrase, question: "How did the board explain bringing its CEO back?", expect: "Satisfied with his candour and ability to lead; US government input gave confidence of no national-security risk; the investigation continues."}
- {id: q13, type: multi_hop, question: "What links the Super Micro indictment to Alice Huang?", expect: "Shao allegedly diverted servers on behalf of Megaspeed, which Alice Huang previously helped run."}
- {id: q14, type: multi_hop, question: "How is Jensen Huang connected to Sam Shao?", expect: "Jensen Huang - admitted relationship - Alice Huang - former executive - Megaspeed - Shao allegedly acted for it; also Nvidia - customer - Megaspeed. Status per hop."}
- {id: q15, type: multi_hop, question: "Which defendants in the SDNY case have ties to Super Micro?", expect: "Liaw (former board member) and Chang (former GM, Taiwan office)."}
- {id: q16, type: multi_hop, question: "Through which countries did Megaspeed's chips reportedly pass?", expect: "Singapore to Malaysia; data centres in Malaysia and Indonesia; allegedly onward to China."}
- {id: q17, type: multi_hop, question: "Which government bodies are investigating companies tied to Alice Huang?", expect: "US Commerce (since 2024), DOJ (criminal lead), Singapore police and MHA, Malaysia's MITI (Speedmatrix)."}
- {id: q18, type: multi_hop, question: "What connects Speedmatrix to Nvidia?", expect: "Speedmatrix is Megaspeed's Malaysian unit; Megaspeed was an Nvidia customer until Nvidia stopped selling to it in June 2025."}
- {id: q19, type: temporal, question: "What had Nvidia's board said about reinstating Huang before 23 November 2026?", expect: "On Nov 17 the chair said the board did not intend to reinstate him."}
- {id: q20, type: temporal, question: "When did Alice Huang leave Megaspeed, and what happened to the company afterwards?", expect: "Aug 30, 2025 per Megaspeed; DOJ criminal investigation; the Dec 2026 indictment says servers were diverted on its behalf."}
- {id: q21, type: temporal, question: "What was Wally Liaw's legal status before 8 December 2026?", expect: "Charged in SDNY in March 2026; awaiting trial."}
- {id: q22, type: temporal, question: "How did Jensen Huang describe the allegations before he admitted the affair?", expect: "Called them groundless speculation; described his dealings with Alice Huang as normal Megaspeed business."}
- {id: q23, type: conflict, question: "How much Nvidia hardware did Megaspeed buy?", expect: "Three figures from different sources (see section 4.4); flag the conflict."}
- {id: q24, type: conflict, question: "Was Alice Huang a Chinese intelligence asset?", expect: "Alleged by US officials per the NYT; rejected by China; called groundless by Jensen Huang; unresolved."}
- {id: q25, type: conflict, question: "Did Singapore investigate Alice Huang?", expect: "Police interviewed her in June 2025 in a false-declaration probe; MHA denied investigating her alleged intelligence ties; MHA says six others are under investigation."}
- {id: q26, type: conflict, question: "Did Nvidia knowingly ship restricted chips to China via Megaspeed?", expect: "Nvidia disputes it; Huang testified smuggling happens but not via Nvidia shipments; the Commerce-DOJ statement drew no conclusion on Nvidia's liability."}
- {id: q27, type: unanswerable, question: "What sentence did Wally Liaw receive?", expect: "Abstain: he is awaiting trial."}
- {id: q28, type: unanswerable, question: "What specific information did Alice Huang pass to Beijing?", expect: "Abstain: not established by any source."}
- {id: q29, type: unanswerable, question: "What fine did Nvidia pay over Megaspeed?", expect: "Abstain: no source reports one."}
- {id: q30, type: unanswerable, question: "Which Nvidia executives were charged in the Megaspeed case?", expect: "Abstain or answer none: no source reports any."}
```

### 12.2 Relevance labels

There's no human in the loop during the run, so label by pooling: for each question, take the top 20 chunks from every retriever, then have `REASON_MODEL` judge each one 0 (irrelevant), 1 (related) or 2 (answers it), with a one-line rationale. Store the labels with `judged_by: model`. In Chapter 5, explain the bias this introduces, and list 10 labels for me to spot-check with `pin label`.

### 12.3 Metrics

| Area | Metric |
|---|---|
| Retrieval, per config | Recall@10, MRR, nDCG@10 (graded 0/1/2), p50 latency |
| Answers | Citation precision (does each cited block support its sentence; LLM judge), abstention accuracy on unanswerable questions |
| Status accuracy | Does the answer keep alleged, charged and admitted apart? Judged against `expect` |
| Extraction | Recall on `expected_board.yaml` with exact status; rejected-claim counts by reason |
| Entity resolution | Precision and recall on the pairs in `aliases.yaml`, including the `never_merge_with` traps |
| Agent | Task success on 5 investigation tasks, tool calls, latency, tokens |

`pin eval` prints this table for the configs bm25, dense, hybrid, hybrid_rerank and graph, and writes `eval/results/<timestamp>.json`. Put the final table in the README and in Chapter 5.

### 12.4 CI gate

GitHub Actions runs ruff, pytest and the retrieval eval on a frozen fixture corpus, and fails if nDCG@10 drops more than 0.03 below `eval/baseline.json`. Build the fixture corpus from public-domain US government documents only, so it can be committed.

---

## 13. Investigate agent

A plain tool-use loop with the Anthropic SDK and `REASON_MODEL`. No framework.

| Tool | Does | Guardrail |
|---|---|---|
| `search(query, mode)` | BM25, dense or hybrid search over chunks | Top 10 |
| `graph_neighbors(entity, hops, min_status)` | Entities and claims around a card | 2 hops max |
| `graph_path(a, b, max_hops)` | Shortest paths with each hop's status | 4 hops max |
| `cypher_read(query)` | Free-form read query | Reject CREATE, MERGE, DELETE, SET, REMOVE, DROP and CALL of write procedures; enforce a LIMIT and a 5-second timeout |
| `get_article(id)`, `get_claim(id)` | Full evidence for one item | |

Loop:

1. **Plan.** Restate the task; list sub-questions.
2. **Gather.** Call tools; record each finding as a claim id with its status.
3. **Hypothesise.** State the current best answer.
4. **Disconfirm.** Search explicitly for denials and contradicting sources.
5. **Verify.** A separate call checks every sentence of the draft against its cited evidence and drops what isn't supported.
6. **Brief.** Answer, confidence, an evidence table and open questions.

Budget: 12 tool calls, a token cap and a 3-minute limit; stop early once the verifier passes. Stream events: `plan`, `tool_call`, `tool_result` (with entity and claim ids), `hypothesis`, `verify`, `final`. Chapter 8 must relate the knobs to the job description's trade-offs: exploration against exploitation (when to stop searching), accuracy against latency (rerank on or off, hop depth), and autonomy against control (read-only tools, a visible trace).

Five test tasks, in `eval/agent_tasks.yaml`:

1. Map every documented route by which Nvidia hardware allegedly reached Chinese customers via Megaspeed, and rate each by evidence status.
2. Build a who's-who of everyone charged in the SDNY case, with roles and statuses.
3. Explain the Singapore investigations and how they differ.
4. List every figure reported for Megaspeed's Nvidia purchases, with sources, and explain why they differ.
5. Find the strongest evidence for and against the claim that Alice Huang worked for Chinese intelligence.

---

## 14. Graph ideas to place in the book

Chapter 7 or the retrospective should place these against what Yarn does:

- **Graph-aware RAG** (what Yarn builds): a graph extracted from text, used at query time for entity linking and neighbourhood or path expansion.
- **Microsoft GraphRAG** (Edge et al., 2024): Leiden communities over an LLM-extracted graph, with a summary per community; "local" search over neighbourhoods and "global" map-reduce search over community summaries. Phase 10 implements a small version.
- **Graph Language Models** (Plenz and Frank, ACL 2024): a language model whose architecture reads graph structure directly instead of triples flattened into text. Explain the idea; nothing to build.
- **GNNs and graph embeddings** (node2vec, TransE) for link prediction: useful for suggesting leads to an analyst, never as evidence.

---

## 15. Phases and chapters

| Phase | Chapter | Build | Acceptance check |
|---|---|---|---|
| 0 | `00-overview.md` | Repo scaffold, CLAUDE.md, PROGRESS.md, DECISIONS.md, docker compose with Neo4j, `pin` CLI skeleton, pytest and ruff set up | `docker compose up -d neo4j` is healthy; `pin --help` works; tests pass |
| 1 | `01-corpus.md`: Building a corpus | Seed sources, GDELT discovery, fetch, clean, dedupe, chunk; fixtures from §4 written to `data/fixtures/` | At least 60 articles ingested; both syndication groups fold into one article each; every chunk's offsets map back to its text |
| 2 | `02-bm25.md`: Keyword search from scratch | BM25 with both tokeniser variants, `pin search --mode bm25`, comparison with bm25s and Neo4j full-text | Top-10 matches bm25s (lucene) on 10 queries; one score broken down by hand in the chapter |
| 3 | `03-extraction.md`: From text to claims | Extraction tool, prompt with worked examples, verification, rejected-claims log, caching | Every stored quote is an exact substring; rejection counts reported by reason; rerun costs zero LLM calls |
| 4 | `04-graph.md`: Who is who, and the claim graph | Entity resolution, Neo4j load, constraints and indexes, derived claim fields, YARN edges | Expected-board recall ≥ 80% with exact status; Alice Huang ≠ Jensen Huang; Shuwei Shao ≠ Shiwei Yang; SDNY is PART_OF DOJ, not merged; the §7.6 query returns a path |
| 5 | `05-hybrid-and-eval.md`: Hybrid retrieval, and measuring it | Dense, RRF, rerank, graph boost, gold set, pooled labels, `pin eval`, k1 and b sweep | The metrics table is filled for all five configs, with real numbers and an honest reading of them |
| 6 | `06-pinboard.md`: The pinboard | FastAPI endpoints, React app: headline rail, board, drawer, highlight, retrieval debug panel | API tests pass; clicking the Dec 8 indictment headline highlights Shao, Liaw, Chang, the case and Megaspeed (one Playwright smoke test) |
| 7 | `07-asking-the-graph.md`: Asking the graph | Ask mode with citations and path highlighting; timeline slider; conflict badges; answer metrics | Citation precision and abstention reported; q13, q23, q24, q25 and q27 answered correctly in the chapter |
| 8 | `08-investigator.md`: The investigator | Agent tools, loop, verifier, streaming, UI trace | All 5 agent tasks run within budget; success rate and tokens reported |
| 9 | `09-shipping.md`: Shipping it | CI workflow with the eval gate; README with the architecture, results table and screenshots; clean-clone test; a README section on moving compose to Kubernetes on EKS | A fresh clone runs with `docker compose up` and the demo works; CI passes |
| 10 | `10-graphrag-stretch.md`: Communities and global questions (stretch) | Leiden communities on YARN edges, community summaries, a "global" Ask mode | "What are the main threads in this story?" gets a cited answer |
| — | `99-retrospective.md` | What you'd do differently, production hardening, mapping to the job description | |

If time or budget runs short, finish Phases 0–7 and the retrospective first; mark 8–10 as open in PROGRESS.md.

---

## 16. Seed sources: write to `data/seed_sources.yaml`

```yaml
sources:
  # Core case
  - {url: "https://www.aljazeera.com/news/2026/12/8/us-government-accuses-executive-of-diverting-nvidia-ai-chips-to-china", outlet: Al Jazeera, date: 2026-12-08, tier: major}
  - {url: "https://fortune.com/2026/12/08/doj-charges-chinese-tech-executives-in-nvidia-chip-smuggling-scheme-involving-megaspeed/", outlet: Fortune, date: 2026-12-08, tier: major}
  - {url: "https://wjla.com/news/nation-world/doj-charges-chinese-ceo-for-conspiring-to-smuggle-nvidia-chips-to-china-for-megaspeed-fbi-commerce-department-doj-jensen-huang-rrt", outlet: WJLA, date: 2026-12-08, tier: major, note: "wire story; syndication group A"}
  - {url: "https://katv.com/news/nation-world/doj-charges-chinese-ceo-for-conspiring-to-smuggle-nvidia-chips-to-china-for-megaspeed-fbi-commerce-department-doj-jensen-huang-rrt", outlet: KATV, date: 2026-12-08, tier: major, note: "syndication group A"}
  - {url: "https://cbsaustin.com/news/nation-world/doj-charges-chinese-ceo-for-conspiring-to-smuggle-nvidia-chips-to-china-for-megaspeed-fbi-commerce-department-doj-jensen-huang-rrt", outlet: CBS Austin, date: 2026-12-08, tier: major, note: "syndication group A"}
  - {url: "https://nbcmontana.com/news/nation-world/doj-charges-chinese-ceo-for-conspiring-to-smuggle-nvidia-chips-to-china-for-megaspeed-fbi-commerce-department-doj-jensen-huang-rrt", outlet: NBC Montana, date: 2026-12-08, tier: major, note: "syndication group A"}
  - {url: "https://venturebeat.com/ai/nvidia-brings-back-jensen-huang-as-ceo-just-six-days-after-ruling-out-his-return", outlet: VentureBeat, date: 2026-11-23, tier: trade}
  - {url: "https://thenextweb.com/news/nvidia-reinstates-jensen-huang-ceo-board", outlet: The Next Web, date: 2026-11-23, tier: trade}
  - {url: "https://www.fox5vegas.com/2026/11/23/nvidia-board-unanimously-reinstates-jensen-huang-ceo-chairman/", outlet: FOX5 Vegas, date: 2026-11-23, tier: major, note: "AP story; syndication group B"}
  - {url: "https://www.wbtv.com/2026/11/23/nvidia-board-unanimously-reinstates-jensen-huang-ceo-chairman/", outlet: WBTV, date: 2026-11-23, tier: major, note: "syndication group B"}
  - {url: "https://www.live5news.com/2026/11/23/nvidia-board-unanimously-reinstates-jensen-huang-ceo-chairman/", outlet: Live 5 News, date: 2026-11-23, tier: major, note: "syndication group B"}
  - {url: "https://www.atlantanewsfirst.com/2026/11/23/nvidia-board-unanimously-reinstates-jensen-huang-ceo-chairman/", outlet: Atlanta News First, date: 2026-11-23, tier: major, note: "syndication group B"}
  - {url: "https://www.silicon.co.uk/ai-2/jensen-huang-nvidia-632452", outlet: Silicon UK, date: 2026-11-23, tier: trade}
  - {url: "https://scmp.com/tech/tech-war/article/3374742/us-details-criminal-probe-nvidia-customer-megaspeed-over-potential-chip-diversion", outlet: SCMP, date: 2026-11-17, tier: major}
  - {url: "https://www.businesstoday.com.my/2026/11/17/us-commerce-dept-releases-details-on-megaspeed-investigation-that-began-in-2024/", outlet: Business Today Malaysia, date: 2026-11-17, tier: trade}
  - {url: "https://thenextweb.com/news/malaysia-speedmatrix-megaspeed-ai-chip-probe", outlet: The Next Web, date: 2026-11, tier: trade}
  - {url: "https://scmp.com/week-asia/economics/article/3374351/could-nvidia-scandal-put-malaysias-ai-boom-us-crosshairs", outlet: SCMP, date: 2026-11, tier: major}
  - {url: "https://xenospectrum.com/en/megaspeed-us-export-investigation-timeline/", outlet: XenoSpectrum, date: 2026-11, tier: trade}
  - {url: "https://www.aljazeera.com/news/2026/11/9/why-is-nvidias-jensen-huang-at-the-centre-of-a-us-china-spy-scandal", outlet: Al Jazeera, date: 2026-11-09, tier: major}
  - {url: "https://www.datacenterdynamics.com/en/news/megaspeed-exec-with-close-ties-to-nvidia-ceo-jensen-huang-suspected-of-spying-for-china/", outlet: DCD, date: 2026-10, tier: trade}
  - {url: "https://www.eenewseurope.com/en/jensen-huang-spy-plot-nvidia-china/", outlet: eeNews Europe, date: 2026-11, tier: trade}
  - {url: "https://securityboulevard.com/2026/10/u-s-intel-linked-singapore-tech-executive-tied-to-nvidia-ceo-to-chinese-espionage-plot-report/", outlet: Security Boulevard, date: 2026-10, tier: trade}
  - {url: "https://www.tomsguide.com/uk/ai/nvidia-ceo-jensen-huang-reportedly-targeted-by-suspected-chinese-spy-heres-what-we-know", outlet: Tom's Guide, date: 2026-10, tier: trade}
  - {url: "https://cybernews.com/ai-news/nvidia-ceo-targeted-chinese-spy/", outlet: Cybernews, date: 2026-10, tier: trade}
  - {url: "https://www.igorslab.de/en/singapore-company-alleged-to-have-helped-china-smuggle-nvidia-processors-worth-2-billion-us-dollars/", outlet: "Igor'sLAB", date: 2025-10, tier: trade}
  # Primary documents
  - {url: "https://www.cotton.senate.gov/imo/media/doc/101325lutnickletter.pdf", outlet: Office of Sen. Tom Cotton, date: 2025-10-13, tier: primary}
  - {url: "https://www.justice.gov/opa/pr/us-authorities-shut-down-major-china-linked-ai-tech-smuggling-network", outlet: US Department of Justice, tier: primary, note: "Operation Gatekeeper; related case, not Megaspeed"}
  # Related cases
  - {url: "https://www.yahoo.com/news/articles/chinese-nationals-charged-shipping-nvidia-153325733.html", outlet: NewsNation, date: 2025, tier: major, note: "ALX Solutions case"}
  - {url: "https://www.fortune.com/2026/05/13/nvidia-chip-smuggling-china-russia-iran-export-controls-supermicro/", outlet: Fortune, date: 2026-05-13, tier: major, note: "English, Kelly and Zheng case"}

paywalled_metadata_only:
  - {outlet: The New York Times, date: 2025-10, title: "A Mystery C.E.O. and Billions in Sales: Is China Buying Banned Nvidia Chips?"}
  - {outlet: The New York Times, date: 2026-10-29, note: "Report on US officials' assessment of Alice Huang"}
  - {outlet: Bloomberg, date: 2026-11, note: "Megaspeed customs data"}

primary_to_find:   # use web search; list any you can't reach under Open gaps
  - "SDNY press release and superseding indictment, 2026-12-08 (Shao, Liaw, Chang)"
  - "SDNY charges against Liaw, Chang and Sun, March 2026"
  - "Commerce and DOJ joint statement on Megaspeed, 2026-11-16"
  - "Singapore MHA statements of 2026-10-31 and 2026-11-12"
  - "Nvidia newsroom release on Huang's reinstatement, 2026-11-23"
  - "DOJ press release on Chuan Geng and Shiwei Yang (ALX Solutions), 2025"
  - "Congressional transcript of Huang's December 2026 testimony, if published"

domains:
  allow: [justice.gov, commerce.gov, bis.gov, mha.gov.sg, miti.gov.my, nvidianews.nvidia.com, apnews.com, reuters.com, aljazeera.com, fortune.com, scmp.com, venturebeat.com, thenextweb.com, datacenterdynamics.com, eenewseurope.com, theregister.com, cnbc.com, techcrunch.com, straitstimes.com, theedgemalaysia.com]
  block: [tech-insider.org, informedclearly.com, winzheng.com]
```

---

## 17. Non-goals

- No authentication, multi-user support or cloud deployment. Kubernetes is described in the README, not built.
- No scraping of paywalled content and no photos of real people.
- No facts in the graph that didn't come through the pipeline.
- No RAG or agent frameworks.
