# 00 · Overview: the book, the system, and the scaffold

## What this book is

This book explains Project Yarn, one chapter per build phase, in the order it was built. Each chapter assumes you read the one before it. By the end you will have seen, from the inside, every mechanism a "Senior Data Scientist, Agentic Systems" role asks about: keyword search (BM25) written from scratch, dense vector search, hybrid fusion, reranking, a knowledge graph in a graph database, graph-aware retrieval, LLM extraction with verification, retrieval and answer evaluation, a tool-using agent, an API, Docker and CI.

The running example is one news story: Nvidia chips allegedly diverted to China through the Singapore company Megaspeed; the related Super Micro criminal case in the Southern District of New York; and the reported US assessment that a former Megaspeed executive, Alice Huang, was a Chinese intelligence asset, which Jensen Huang, Nvidia's CEO, has called groundless.

![The finished pinboard: entities pinned to the board, joined by sourced, status-aware threads; headlines on the left, evidence on the right, a timeline below](../img/board-overview.png)

### How to read it

- Read in order. Every chapter opens with **Where we are** (a recap with links) and ends with **The running question** and an **Interview drill**.
- **The running question** is always the same: *"What links the Super Micro indictment to Alice Huang?"* Watching the answer improve chapter by chapter is the clearest way to see what each layer adds.
- **What went wrong** sections are real. They are the best material for interview stories ("tell me about a time a pipeline surprised you").
- Code excerpts are short; follow the file paths for the whole thing.
- Terms in **bold** on first use are defined there and collected in the [glossary](#glossary) at the end of this file, which grows with every chapter.

### Two corpora

The system was built and first measured on a corpus of 82 articles with 30 test questions. Later the corpus grew to 164 headlines and the test set to 60 questions, and the evaluations were run again.

- Chapters 1 to 4 and 6 describe the build on the first corpus. Their counts (288 chunks, 567 claims and so on) are the ones from that build.
- Chapters 5, 7, 8 and 9 report the evaluations on the larger corpus, next to the first results. Some conclusions changed, and the chapters say which.
- Chapter 10 was not remeasured.
- The retrospective puts both sets of numbers side by side.

### Chapter map

| # | Chapter | You learn |
|---|---|---|
| 00 | Overview (this file) | The architecture; the scaffold; Neo4j in Docker |
| 01 | [Building a corpus](01-corpus.md) | Fetching, cleaning, deduplication with shingles, chunking with offsets |
| 02 | [Keyword search from scratch](02-bm25.md) | BM25, tokenisation, stemming, testing against a reference |
| 03 | From text to claims | LLM extraction with forced tool use, verification, caching |
| 04 | Who is who, and the claim graph | Entity resolution, claim nodes, derived edges, Cypher |
| 05 | Hybrid retrieval, and measuring it | Dense search, RRF, reranking, graph boost, nDCG |
| 06 | The pinboard | FastAPI, React and Cytoscape |
| 07 | Asking the graph | Cited, status-aware answers; abstention |
| 08 | The investigator | A plain tool-use agent loop with a verifier |
| 09 | Shipping it | CI with an evaluation gate, Docker, Kubernetes notes |
| 10 | Communities and global questions | Leiden communities, a small GraphRAG |
| 99 | Retrospective | What I'd change; production hardening; job mapping |

## Where we are

Nothing yet. This chapter sets up the empty workshop: the repository, the database and the command line that every later chapter adds to.

## What this chapter adds

A repository with the layout from the spec, a Neo4j graph database running in Docker, a `pin` command-line skeleton, and pytest and ruff wired up. Nothing here is clever. It exists so that every later phase can run, test and commit the same way.

```mermaid
flowchart LR
  subgraph OFFLINE
    S[Sources] --> F[Fetch, clean, dedupe, chunk] --> X[LLM extraction] --> V[Verify] --> R[Resolve entities] --> L[Load]
  end
  subgraph STORES
    N[(Neo4j)]:::new
    B[(BM25 index on disk)]
  end
  subgraph ONLINE
    UI[React pinboard] <--> API[FastAPI] --> RET[BM25 + dense -> RRF -> rerank -> graph] --> ANS[LLM answer / agent]
  end
  L --> N
  L --> B
  RET --> N
  CLI[pin CLI skeleton]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

Red boxes are what exists after this chapter. The rest is the map for the chapters to come.

## Concepts

**Knowledge graph.** A **knowledge graph** stores facts as **nodes** (things, such as a person or a company) and **edges** (relationships between them, such as "executive of"). Yarn stores one more kind of thing as a node: the **claim**. "Shuwei Shao acted for Megaspeed" is not stored as a bare edge, because it needs a status (it is *charged*, not proven), several sources, and possibly denials. A node can hold all of that; an edge in most graph models is awkward to hang many pieces of evidence from. Chapter 4 builds this.

**Property graph and Neo4j.** Neo4j is a **property graph** database: nodes have labels (`:Person`, `:Claim`) and key-value properties, and relationships have a type (`:SUPPORTED_BY`) and properties too. You query it with **Cypher**, a pattern language: `MATCH (p:Person)-[:YARN]->(o:Organization) RETURN p, o` reads almost like the picture it describes. Neo4j 5 also has a **full-text index** (built on **Lucene**, the same search library behind Elasticsearch) and a native **vector index**, which we will use in Chapters 2 and 5.

**Docker Compose.** **Docker** runs software in isolated containers. **Docker Compose** describes several containers in one file (`docker-compose.yml`) and starts them together. A **healthcheck** is a command Docker runs inside a container to decide whether it is ready, not just started. Neo4j takes several seconds after starting to accept connections, so "started" is not good enough.

**uv, ruff and pytest.** **uv** manages the Python version, the virtual environment and the dependency lockfile (`uv.lock`) in one fast tool. **ruff** is a linter and formatter. **pytest** runs tests. They are the same three commands in every phase: `uv sync`, `uv run ruff check .`, `uv run pytest`.

## How it's built

**Settings** live in `yarn/config.py`. They are read from the environment, with `.env` loaded first by `python-dotenv`. The API key itself is never stored on the settings object. Only `has_anthropic_key` is exposed, so nothing can accidentally print it:

```python
@property
def has_anthropic_key(self) -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))
```

**The CLI** (`yarn/cli.py`) is plain `argparse`. Every subcommand from the spec (`ingest`, `extract`, `resolve`, `load`, `search`, `ask`, `investigate`, `label`, `eval`) is declared now with its flags; unbuilt ones print "not built yet" and exit with code 2. Later phases replace each placeholder. `pyproject.toml` maps the `pin` script to `yarn.cli:main`, so `uv run pin ...` works anywhere in the repo.

**Neo4j** runs from `docker-compose.yml` with a named volume (so data survives restarts), capped memory (1 GB heap, 512 MB page cache, enough for a few thousand nodes), and credentials taken from `.env`. `yarn/graph/db.py` holds a single cached driver and a `ping()` that runs `RETURN 1`.

**Tests** (`tests/test_phase0.py`) check that `--help` lists every command, that `search` parses its mode flags, and that Neo4j answers. Tests that need Neo4j use a `neo4j_up` fixture that skips them cleanly when the database is down. CI (Chapter 9) depends on that.

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| `argparse` for the CLI | Typer, Click | No dependency, and lazy imports keep `pin --help` instant even once torch is installed |
| HTTP healthcheck for Neo4j | `cypher-shell` with the password | The password version needed the full `.env`, including the Anthropic key, inside the database container |
| `bm25s` as a dev dependency | Runtime dependency | It is a test oracle, not part of the product |
| Claims as nodes | Claims as edges with properties | A claim needs many sources, a derived status and its own denials (Chapter 4) |

Full entries are in [DECISIONS.md](../DECISIONS.md).

## What went wrong

- **The key that wasn't saved.** The prerequisite check failed because `.env` had no API key. After the user said "done", the file was still unchanged (same size, same timestamp): the edit hadn't been saved. Checking the file's modification time was quicker than guessing. The lesson for a pipeline: verify state; don't trust a report that something happened.
- **A healthcheck that leaked secrets.** The first `docker-compose.yml` passed `env_file: .env` to the Neo4j container so its healthcheck could log in with `cypher-shell`. That put the Anthropic key inside a database container that has no use for it. The fix was to probe Neo4j's HTTP port, which needs no credentials, and to check Bolt with real credentials from the host in `pin health`.

## Try it

```bash
uv sync
docker compose up -d neo4j
docker inspect -f '{{.State.Health.Status}}' yarn-neo4j-1   # healthy
uv run pin --help
uv run pin health
uv run pytest -q
```

`pin health` prints:

```
neo4j: ok (bolt://localhost:7687)
anthropic key: set
```

and pytest prints `3 passed`.

## The running question

*"What links the Super Micro indictment to Alice Huang?"*

```
$ uv run pin search "What links the Super Micro indictment to Alice Huang?"
`pin search` is not built yet (see PROGRESS.md).
```

There is nothing to search yet. Chapter 1 builds the corpus; Chapter 2 gives this command its first real answer.

## Interview drill

1. **Why run Neo4j in Docker instead of installing it?** *Reproducibility: the same image and version on every laptop and in CI, a disposable volume, and the rest of the system can join the same compose network later.*
2. **What is a healthcheck, and why does "container started" not mean "ready"?** *Docker runs a command inside the container until it succeeds. Neo4j starts its JVM, recovers its store and only then opens Bolt, which takes several seconds. Clients that connect on "started" fail intermittently.*
3. **Why store claims as nodes rather than edges?** *A proposition carries many pieces of evidence (each with its own quote and status), a derived overall status, and denials. Edges with list properties can't be indexed or traversed per piece of evidence; nodes can. The board still gets simple edges, derived from claims.*
4. **How do you keep secrets out of logs and containers?** *Load them from a gitignored file, expose only "is it set", pass them only to processes that need them, and don't log them. The healthcheck story above is a concrete example.*
5. **What breaks first at 100 times the data?** *Not the scaffold. The first pressure points are later: the in-memory BM25 index, per-chunk LLM extraction cost, and the Neo4j heap at 1 GB. Here, the fixed memory caps in compose would need raising, and the single-node Community edition has no clustering.*

## Glossary

| Term | Meaning | First used |
|---|---|---|
| Abstention | Declining to answer when the sources don't support one, while saying what is missing | 07 |
| Agent loop | Model call → run tool calls → append results → repeat, until no tool call or the budget runs out | 08 |
| Allowlist / blocklist | Domains explicitly trusted / explicitly rejected | 01 |
| Analyser (Lucene) | Lucene's tokenisation and normalisation pipeline | 02 |
| API contract | The fixed set of endpoints and response shapes the UI depends on | 06 |
| avgdl | Average document length in tokens | 02 |
| b | BM25 parameter controlling document-length normalisation | 02 |
| Baseline | Committed metric values a gate compares against (`eval/baseline.json`) | 09 |
| Bi-encoder | Model that embeds query and passage separately, so passages can be precomputed | 05 |
| Blocking rule | A hard "never merge" condition checked before any merge | 04 |
| BM25 | Keyword ranking function: IDF × saturating, length-normalised term frequency | 02 |
| Boilerplate removal | Separating a page's main text from navigation and ads | 01 |
| Canonical name | The single name an entity is shown under | 04 |
| Canonical URL | One normalised form of a URL | 01 |
| Character offsets | Start and end positions of a span within a text | 01 |
| Chunk | A passage of roughly 250–400 tokens, the unit of retrieval and extraction | 01 |
| Citation coverage | Share of factual sentences that carry a citation | 07 |
| Citation precision | Share of cited sentences supported by the blocks they cite | 07 |
| Claim | In Yarn, a node holding one sourced proposition with a status and evidence | 00 |
| Claim key | (subject, predicate, object, qualifier, value): what makes two claims the same | 04 |
| Clean-clone test | Running the project from only the files git would ship, to catch hidden local state | 09 |
| Community | A set of nodes with dense edges inside and sparse edges outside | 10 |
| Community summary | A cited, LLM-written description of one community, computed offline | 10 |
| Context block | A numbered passage [C] or claim [K] the answer may cite | 07 |
| Control tool | A tool that reads nothing and exists so a reasoning step arrives as a typed event (plan, hypothesis, draft) | 08 |
| Corpus | The fixed set of documents a system searches | 01 |
| Cross-encoder | Model that reads query and passage together and scores the pair | 05 |
| Cypher | Neo4j's pattern-matching query language | 00 |
| Cytoscape.js | Graph-drawing library that renders nodes and edges on a canvas | 06 |
| Demo corpus | The committed, public-domain slice of the corpus (`demo/`) used by CI and Docker | 09 |
| Denial-only claim | A claim disputed in the corpus but affirmed by no source in it | 04 |
| Dense retrieval | Search by nearest neighbours in an embedding space | 05 |
| Disconfirmation | Looking for evidence against your current hypothesis before concluding | 08 |
| Disk cache | Results stored by content hash so reruns make no calls | 03 |
| Docker / Docker Compose | Containers / a file describing several containers to run together | 00 |
| Effort | API setting that trades model thoroughness for tokens and time | 03 |
| Entity resolution | Deciding which mentions refer to the same real-world entity | 04 |
| Eval gate | A CI step that fails the build when a quality metric drops below a committed baseline | 09 |
| Event cutoff | Only events up to a date, from sources of any date | 07 |
| fcose | Force-directed layout with constraints, used to place cards | 06 |
| Full-text index | An index for keyword search over text fields | 00 |
| GDELT | A free global news index with a document search API | 01 |
| Global search (map-reduce) | Answering from every community summary: map scores each, reduce writes the answer | 10 |
| Gold set | Fixed questions with expected answers, used to evaluate | 05 |
| Graph boost | Score bonus for chunks that are evidence in the query's graph neighbourhood | 05 |
| Guardrail | A check outside the model that blocks unsafe or invalid actions (here: read-only Cypher) | 08 |
| Healthcheck | A command that decides whether a container is ready to serve | 00 |
| Highlight (dim) | Fading everything except the elements of interest | 06 |
| HTTP 403 / 429 | "Forbidden" / "too many requests" | 01 |
| IDF | Inverse document frequency: how rare a term is across documents | 02 |
| Inverted index | Map from each term to the documents (and frequencies) containing it | 02 |
| Jaccard similarity | Intersection over union of two sets | 01 |
| Judge noise | Variation in LLM-judge scores on identical inputs | 07 |
| k1 | BM25 parameter controlling term-frequency saturation | 02 |
| Knowledge graph | Facts stored as nodes (things) joined by edges (relationships) | 00 |
| Leiden | Community detection by greedy moves, refinement and aggregation; communities are guaranteed connected | 10 |
| LLM-as-judge | Using a model to grade relevance or answers, with known biases | 05 |
| Lucene | The open-source search library behind Neo4j full-text and Elasticsearch | 00 |
| Mention | One occurrence of an entity's name in a chunk | 04 |
| Modularity | Within-community edge weight minus its expected value under random rewiring | 10 |
| MRR | Mean reciprocal rank of the first relevant result | 05 |
| Multi-stage build | A Dockerfile whose early stages build artefacts that only the last stage keeps | 09 |
| n_sources | Distinct outlets supporting a claim, syndicated copies folded | 04 |
| nDCG@10 | Graded ranking quality of the top 10, normalised by the ideal | 05 |
| NMI | Normalised mutual information: agreement between two partitions, 0 to 1 | 10 |
| Node / edge | A thing in a graph / a relationship between two things | 00 |
| Normalisation | Rewriting names to a comparable form (case, punctuation, suffixes) | 04 |
| Oracle (testing) | An independent trusted implementation to compare against | 02 |
| Paired bootstrap | Resampling questions to get a confidence interval on a difference | 05 |
| Placeholder | An anonymised party in a legal document (Company-1, the U.S. Manufacturer) | 04 |
| Playwright | Browser automation used for the UI smoke test | 06 |
| Polarity | Whether evidence affirms or denies a claim | 03 |
| Pooling | Judging only the union of top results from several systems | 05 |
| Primary document | A first-hand source: government release, court filing, company filing | 01 |
| Prompt caching | Reusing a stored, byte-identical prompt prefix at a fraction of the input price | 03 |
| Property graph | A graph whose nodes and edges carry labels and key-value properties | 00 |
| Public domain (US federal works) | Works of the US federal government have no copyright (17 U.S.C. §105) | 09 |
| Publication cutoff | Only sources published by a date: "what was known then" | 07 |
| pytest | Python test runner | 00 |
| Query instruction | Prefix an asymmetric embedding model expects on queries only | 05 |
| Reciprocal Rank Fusion (RRF) | Fusion by summing 1/(k + rank) across result lists | 05 |
| Rejection log | Every dropped claim with its reason, for audit | 03 |
| Reranking | Re-scoring a short candidate list with a more expensive model | 05 |
| Resolution parameter (γ) | Knob in RB-configuration modularity: higher γ, smaller communities | 10 |
| robots.txt | A site's rules for automated clients | 01 |
| ruff | Python linter and formatter | 00 |
| Server-sent events (SSE) | A one-way HTTP stream of `event:`/`data:` messages from server to browser | 08 |
| Shingle | A run of k consecutive words | 01 |
| Smoke test | A minimal end-to-end test that the main path works | 06 |
| Snapshot | In-memory copy of the pipeline outputs that the API serves | 06 |
| Status | How firmly a claim is asserted, from `reported` to `convicted` | 03 |
| Stemming | Cutting words to a crude root so inflections match | 02 |
| Stopword | A common function word left out of the index | 02 |
| Strict tool | A tool whose input the API guarantees to match its JSON Schema | 03 |
| Syndication | One story republished by several outlets | 01 |
| Term frequency (TF) | How often a term occurs in one document | 02 |
| Time-sliced derivation | Recomputing claim status and edges from evidence published up to a date | 06 |
| Token | A word-piece; approximated here as one word or punctuation mark | 01 |
| Tokeniser | Turns text into the terms an index counts | 02 |
| Tool budget | Limits on tool calls, tokens and time for one agent run | 08 |
| Tool use | The model returns structured arguments by calling a declared tool | 03 |
| trafilatura | Python library for boilerplate removal and metadata | 01 |
| Union-find | Data structure that merges sets and finds a set's representative | 04 |
| uv | Python version, environment and lockfile manager | 00 |
| Value conflict | Same claim with different reported amounts; flagged, not resolved | 04 |
| Vector index | An index for nearest-neighbour search over embeddings | 00 |
| Verification | Deterministic checks that drop unsupported LLM claims | 03 |
| Verifier | A separate model call that checks each sentence against the text it cites | 08 |
| Vocabulary mismatch | Relevant text using different words from the query | 02 |
| Watchdog | A timer that aborts a call that runs past a wall-clock deadline | 03 |
| Worked example | A demonstration input and output in the prompt, including what not to extract | 03 |
| YARN edge | Derived entity-to-entity edge the board draws, with strongest status and source count | 04 |
