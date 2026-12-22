# Decisions

One entry per decision: date, phase, decision, alternatives, why.

### 2026-12-17 · Phase 0 · CLI uses argparse
- **Decision:** `pin` is built on the standard-library `argparse`, with lazy imports per subcommand.
- **Alternatives:** Typer, Click.
- **Why:** No extra dependency, and `pin --help` stays fast because heavy modules (torch, neo4j) load only when a command needs them.

### 2026-12-17 · Phase 0 · python-dotenv added
- **Decision:** Add `python-dotenv` to read `.env`.
- **Alternatives:** Hand-written parser; require `export` in the shell.
- **Why:** Tiny, standard, and it keeps secrets out of shell history. Not in §6, hence this entry.

### 2026-12-17 · Phase 0 · numpy as a direct dependency
- **Decision:** Depend on numpy directly.
- **Alternatives:** Pure-Python lists.
- **Why:** BM25 scoring and cosine similarity are vector operations; numpy arrives with sentence-transformers anyway.

### 2026-12-17 · Phase 0 · Neo4j healthcheck over HTTP
- **Decision:** The compose healthcheck probes `http://localhost:7474` with wget.
- **Alternatives:** `cypher-shell -p $NEO4J_PASSWORD 'RETURN 1'`.
- **Why:** The cypher-shell version needed the password inside the container's environment, which meant passing the whole `.env` (including the Anthropic key) into the Neo4j container. Probing HTTP needs no secret. `pin health` then checks Bolt with real credentials.

### 2026-12-17 · Phase 0 · bm25s is a dev dependency
- **Decision:** `bm25s` lives in the dev group.
- **Alternatives:** Runtime dependency.
- **Why:** It is only a reference implementation used to test our BM25, not part of the served system.

### 2026-12-17 · Phase 1 · Extra sources found by web search
- **Decision:** Keep the spec's seed list verbatim and add an `extra_sources` section to `data/seed_sources.yaml`: 11 primary documents (DOJ, SDNY, CDCA, Commerce, Singapore Police, the Nvidia 8-K exhibit, Sen. Cotton, MITI) and 46 articles from established outlets.
- **Alternatives:** Rely on GDELT alone to reach 60 articles.
- **Why:** The seed list has 29 URLs, and GDELT's DOC API searches only a rolling three-month window and throttles hard. Web search also found most of the §16 `primary_to_find` documents, which the spec asks for anyway.

### 2026-12-17 · Phase 1 · Blocklist extended
- **Decision:** Add `extra_block` (22 domains) for content farms and AI-generated aggregators that appeared in search results (explainx.ai, archyde.com, letsdatascience.com, and so on).
- **Alternatives:** Allowlist-only.
- **Why:** §5 says to skip content farms; listing them makes that auditable. GDELT results still need to pass the allowlist too.

### 2026-12-17 · Phase 1 · pypdf for PDFs
- **Decision:** Add `pypdf` to extract text from PDF primary documents (the Commerce–DOJ joint statement, the MITI statement).
- **Alternatives:** pdfminer.six, PyMuPDF.
- **Why:** Pure Python, no system libraries, and good enough for text-only government PDFs. Not in §6, hence this entry.

### 2026-12-17 · Phase 1 · Token counts without a tokenizer
- **Decision:** For chunk sizing, count "tokens" as words plus punctuation marks (regex `\w+|[^\w\s]`).
- **Alternatives:** tiktoken or the Anthropic token-counting API.
- **Why:** Chunk size only has to land roughly in the 250–400 range. The regex count runs within about 10–20% of BPE counts on English news, needs no dependency, and is deterministic.

### 2026-12-17 · Phase 1 · Only originals are chunked
- **Decision:** Syndicated copies stay as Article nodes (they count as distinct outlets for `n_sources`), but only the original's text is chunked and later extracted.
- **Alternatives:** Chunk everything and dedupe at query time.
- **Why:** Copies would fill the top-10 with near-identical chunks and pay for extraction several times over for the same text.

### 2026-12-17 · Phase 1 · Respect 403s
- **Decision:** A 403 or a robots.txt disallow is logged as a failure and never retried with a browser User-Agent.
- **Alternatives:** Spoof a browser UA.
- **Why:** §2.5 politeness. Those sources go to "Open gaps".

### 2026-12-17 · Phase 2 · BM25 sums over unique query terms
- **Decision:** A query word repeated in the query counts once.
- **Alternatives:** Sum duplicates, as Lucene's BooleanQuery does.
- **Why:** Natural-language questions repeat words ("Huang ... Huang") without meaning extra weight. The bm25s comparison receives the same deduplicated tokens.

### 2026-12-17 · Phase 3 · `tool_choice: auto` + `strict: true` instead of forced tool use
- **Decision:** The extraction call offers one tool, `record_extraction`, with `strict: true`, `tool_choice: {"type": "auto"}`, and a prompt rule telling the model to always call it. If a response has no tool call, the code reminds the model once and retries.
- **Alternatives:** `tool_choice: {"type": "tool", "name": "record_extraction"}` as §8.5 says; structured outputs (`output_config.format`).
- **Why:** On claude-sonnet-5-5, forced tool choice (`any`/`tool`) returns HTTP 400. Strict mode still guarantees the schema. Because strict mode needs every property listed as required, the optional fields became required-but-nullable. Spec §8.5 updated.

### 2026-12-17 · Phase 3 · Effort `medium`; no temperature
- **Decision:** Extraction runs at `output_config.effort = "medium"`, with thinking left adaptive. Summaries run at `low`.
- **Alternatives:** `low` (cheaper); `high`.
- **Why:** On a probe chunk, low and medium returned identical claims (6) and took 6.3 s vs 7.3 s. Medium is the safer default for status judgements. Temperature can't be set on this model, so reproducibility comes from the disk cache, not from sampling settings.

### 2026-12-17 · Phase 3 · Streaming calls with a 180 s timeout
- **Decision:** Every LLM call goes through `yarn/llm.py`, which streams (`messages.stream` + `get_final_message`), sets a 180 s per-request timeout with 4 retries, and appends usage to `data/processed/llm_usage.jsonl`.
- **Alternatives:** Plain `messages.create` with SDK defaults.
- **Why:** The first smoke run hung for over 5 minutes on non-streaming calls. Streaming plus an explicit timeout ended the stall. The usage log is how each chapter reports calls and tokens per phase.

### 2026-12-17 · Phase 3 · Cache key includes a prompt version
- **Decision:** The extraction cache is keyed by sha256(prompt version, chunk text, outlet, date, headline). The prompt version hashes the system prompt, tool schema, model and effort. Failed calls are not cached.
- **Alternatives:** Key by chunk text alone (the spec's "keyed by chunk hash").
- **Why:** Editing the prompt must invalidate old extractions, or the cache silently serves stale output. Failures are retried on the next run.

### 2026-12-17 · Phase 3 · Verification tolerances
- **Decision:** A quote counts as an exact substring after collapsing whitespace and unifying curly/straight quote marks only. The stored quote and offsets are re-cut from the original chunk text. "Status must not outrun the wording" is a cue-word check for `charged`, `admitted`, `pleaded_guilty` and `convicted` in the sentence(s) containing the quote. Entity-type constraints per predicate are also enforced.
- **Alternatives:** Fuzzy quote matching; an LLM judge for status.
- **Why:** Deterministic and explainable. Tool JSON can differ in quote-mark escaping, which shouldn't reject a faithful quote. Weak statuses (`reported`, `alleged_by_officials`, `confirmed_by_party`) need no cue, since over-claiming is the failure that matters.

### 2026-12-17 · Phase 3 · A wall-clock watchdog on every LLM call
- **Decision:** `yarn/llm.py` starts a `threading.Timer` for each streamed call. If no complete response arrives within the deadline (150 s by default; a normal extraction takes about 7 s), the timer closes the stream from another thread, the call raises `CallTimeout`, and it is retried up to 3 times. Timeouts are logged to the usage log.
- **Alternatives:** Rely on the HTTP read timeout; `future.result(timeout=…)` on a thread pool.
- **Why:** The second run stalled again with streaming on: 8 workers sat idle for over 8 minutes while a fresh call answered in 0.7 s with no rate limiting. Keep-alive pings on an open stream reset the read timeout, so it never fires. A future timeout would leave the hung thread holding a connection. Closing the stream frees it.

### 2026-12-17 · Phase 4 · Legal cases are identified by their defendants
- **Decision:** A generic LegalCase mention ("the indictment", "superseding indictment", "criminal complaint") is keyed by (article, name). Mentions that share a defendant (a resolved person with CHARGED_IN or PLEADED_GUILTY_IN to it) are unioned into one case. A case is named by its caption when a source gives one, else by its most specific surface, else "Case against X and Y".
- **Alternatives:** Treat every "indictment" as one entity; ask the LLM to name each case.
- **Why:** "The indictment" means different cases in different articles. The defendants are what identify a case. The DOJ release gives the caption "United States v. Liaw, et al.", so per §4.3 the fixture placeholder "SDNY superseding indictment" was replaced with it (4 lines).

### 2026-12-17 · Phase 4 · DOJ placeholders are never merged
- **Decision:** "the U.S. Manufacturer", "Company-1", "Broker-1" and similar are entities of their own, flagged `placeholder`, and never fuzzy- or LLM-merged.
- **Alternatives:** Merge "the U.S. Manufacturer" into Super Micro Computer.
- **Why:** Prosecutors deliberately don't name them, and no source in the corpus states the identification in a sentence. Merging would turn the press's inference into a `charged` claim against Super Micro. Super Micro's edges come from sources that name it (status `reported`), which matches the expected board.

### 2026-12-17 · Phase 4 · Surname-only mentions resolve against the whole corpus
- **Decision:** A one-token person name ("Liaw", "Huang") links directly only when exactly one full-named person in the corpus has that surname. Otherwise the LLM chooses from passages of the chunk, or answers "unclear".
- **Alternatives:** Link to the unique same-surname person in the same article.
- **Why:** The article-local rule linked "Huang resigned on Thursday after 33 years" to Alice Huang, because that article names only her in full. Shared surnames need context, not position.

### 2026-12-17 · Phase 4 · Aliases beyond the spec live in `data/aliases_extra.yaml`
- **Decision:** `data/fixtures/aliases.yaml` stays verbatim; three general-knowledge aliases (PRC → China, United States Department of Justice, SPF) live in a separate file. Alias lookup also tries names without a leading country word ("Singapore's MHA" → MHA; "Ministry of Investment…" → "Malaysia Ministry of Investment…").
- **Alternatives:** Edit the fixture.
- **Why:** Keeps the spec's fixture auditable, and separates case facts from general knowledge.

### 2026-12-17 · Phase 4 · Fixture YAML quoting fixed
- **Decision:** Quoted `"Malaysia Ministry of Investment, Trade and Industry"` in `expected_board.yaml`.
- **Why:** In a YAML flow mapping the unquoted comma cut the value to "Malaysia Ministry of Investment". It was a bug in the spec's fixture, not in the pipeline.

### 2026-12-17 · Phase 4 · n_sources counts original reporting (reverses a Phase 1 note)
- **Decision:** `n_sources` = distinct outlets among the claim's supporting (original) articles. Syndicated copies add to a separate `n_outlets_incl_syndication`.
- **Alternatives:** Count copies as sources (my Phase 1 note).
- **Why:** §7.4 says "after syndicated copies are folded": five TV stations running one wire story are one source of evidence. The wider reach is still visible in the second field.

### 2026-12-17 · Phase 4 · Evidence dedupe keeps the stronger licensed status
- **Decision:** The same quote reached through two overlapping chunks is one SUPPORTED_BY edge. If the two extractions judged its status differently and both passed verification, the stronger one is kept.
- **Why:** Ting-Wei Sun's guilty plea was labelled `charged` in one chunk and `pleaded_guilty` in the next. First-seen-wins hid the plea.

### 2026-12-17 · Phase 4 · Value conflicts compare parsed amounts
- **Decision:** `value_conflict` is set only when the same (subject, predicate, object) carries two different *money amounts* (parsed and rounded to $0.1bn). Non-numeric values ("largest customer in south-east asia", "ceo and president") don't conflict.
- **Alternatives:** Any two different non-null value strings (the literal §7.1 rule).
- **Why:** The literal rule flagged "about $4.8bn" vs "more than $4.8bn" and job titles. §4.4's real conflicts ($4.8bn vs $4.6bn vs $2bn) are still flagged.

### 2026-12-17 · Phase 4 · Entities and claims are rebuilt on every load
- **Decision:** `pin load` runs `DETACH DELETE` on Entity and Claim nodes, then re-creates them from `entities.jsonl` and the claim build. Ids are content hashes, so the result is deterministic.
- **Alternatives:** Incremental MERGE.
- **Why:** Resolution changes can retire entities, and MERGE alone would leave them behind. At ~100 entities a rebuild takes about a second. The graph logic is plain Python (`yarn/graph/claims.py`, also written to jsonl) so it can be tested without Neo4j.

### 2026-12-17 · Phase 5 · Relevance labels: pooled, model-judged, reference answer shown
- **Decision:** For each answerable gold question, the top 20 of bm25, bm25_stem, dense, hybrid, hybrid_rerank and graph are pooled. `REASON_MODEL` (effort medium, strict tool, batches of 15) grades each chunk 0/1/2 and is shown the question's `expect` note as a "reference answer (may be incomplete)". Sweep configs' unjudged top-10s are judged in a second pass. The 4 unanswerable questions are not judged: they have no relevant chunks by construction, and Phase 7 evaluates them as abstentions.
- **Alternatives:** Judge without the reference; judge only the five main configs.
- **Why:** Without the reference, "answers it" is ambiguous for multi-part questions. Judging sweep top-10s keeps the parameter studies from being biased toward the default config (judged@10 is reported anyway).

### 2026-12-17 · Phase 5 · Metric definitions
- **Decision:** Relevant = grade 2. Recall@10 = found / min(#relevant, 10), so a question with 25 relevant chunks can still score 1. MRR uses the first grade-2 chunk. nDCG@10 uses gain 2^g−1 against the ideal ordering of all judged chunks. Unjudged = 0. Questions are averaged equally.
- **Why:** Syndication folding leaves many outlets retelling one fact, so uncapped recall would punish every config for the corpus's redundancy.

### 2026-12-17 · Phase 5 · Graph step details
- **Decision:** Query entity linking is longest-n-gram-first over canonical names and aliases (entities plus alias files), exact then rapidfuzz ratio ≥ 90 for the same n-gram length; generic bodies and placeholders are never linked. Hops are a parameter (1 or 2, tuned with λ). Connection questions (≥ 2 linked entities plus "connect/link/tie/between…") add at most 3 evidence chunks per path hop, strongest status first, to the rerank pool.
- **Why:** Longest match stops "Huang" inside "Jensen Huang" from also linking Alice. Every evidence chunk of a 28-outlet edge would flood the reranker with near-duplicates.

### 2026-12-17 · Phase 5 · Eval code lives in `yarn/evaluation/`
- **Decision:** The logic is in `yarn/evaluation/{judge,metrics,run}.py`; `eval/run_eval.py` (the spec's path) is a thin wrapper around `pin eval`. Query-level caches (dense results, rerank logits, graph context) make sweeps cheap; latency is measured in a separate pass with every cache cleared.
- **Why:** The CLI, CI and the API all import the same code.

### 2026-12-17 · Phase 5 · Tuned defaults: λ = 0.1, 1 hop; BM25 k1 = 1.2, b = 0.75, unstemmed in hybrid
- **Decision:** Graph boost λ = 0.1 (best MRR 0.879, nDCG tied with 0.2–0.5), 1 hop. BM25 keeps its defaults and the unstemmed tokeniser.
- **Alternatives:** λ = 0.2 (spec start), 2 hops; k1 = 2.0, b = 0.25 (best nDCG 0.708); stemmed BM25 (nDCG +0.019, MRR −0.014).
- **Why:** Every difference is within noise on 26 questions, and it was tuned on the test set. The k1/b surface is flat (0.670–0.708). 2 hops reaches half the graph through the Nvidia and Megaspeed hubs and is never better than 1.

### 2026-12-17 · Phase 6 · Board endpoints from an in-memory snapshot; `derive(as_of)` extracted
- **Decision:** `/graph`, `/articles`, `/entities`, `/edges/.../evidence` read the pipeline's jsonl outputs into memory and re-run the pure `derive(claims, as_of)` (moved out of `build_graph`) per request. Search stays on Neo4j. YARN edges get stable ids `y_<sha1(s|p|o)[:12]>`, stored on the Neo4j relationship too.
- **Alternatives:** Time-sliced Cypher over SUPPORTED_BY with article dates.
- **Why:** The timeline needs status, n_sources and disputes re-derived from the evidence available on a date. The rules exist once, in tested Python (~3 ms per slice at 155 claims). A test asserts that the API's edge ids equal Neo4j's YARN ids.

### 2026-12-17 · Phase 6 · API served at `/` and `/api`; web app built into `web/dist`
- **Decision:** The same router is mounted twice. FastAPI serves the built app at `/`; `npm run dev` proxies `/api` to :8000.
- **Why:** The §10 contract stays at the root while the single-page app owns `/`. One process in production.

### 2026-12-17 · Phase 6 · UI interpretations
- **Decision:** Double-click on a card highlights its 1-hop neighbourhood, rather than adding hidden cards (the board shows all 75 connected entities). Card art is generated SVG (pin, monogram, type decoration); fonts are bundled with `@fontsource/special-elite`; positions are laid out once with fcose and kept in localStorage; full article text is shown only on request.
- **Why:** The whole graph fits on one board, so focusing is the useful gesture. There are no image assets and no photos of people (§5), and no third-party font requests from a local tool. Fixed positions make the timeline replay readable.
- **Dependencies added (web):** react, cytoscape, cytoscape-fcose, @fontsource/special-elite, @playwright/test (all §6.2 or font packaging).

### 2026-12-18 · Phase 7 · REASON_MODEL switched from Opus 5.5 to Sonnet 5.5
- **Decision:** Answering (Ask) and LLM judging use `claude-sonnet-5-5` from Phase 7 on (`.env`, `.env.example`, config default). Phase 5's relevance labels, judged by Opus, stay as they are, cached in `eval/labels.jsonl`.
- **Alternatives:** Keep Opus; Haiku 5.5 for the judge.
- **Why:** The user asked for a lighter model after the API spend limit was hit. Sonnet costs half as much per token, and the Ask scores were within the judge's run-to-run noise of the partial Opus run (13 questions: citation precision 0.945, 12/13 correct, vs Sonnet 0.87–0.92 on all 30). Haiku was not tried as the judge: judging status language is the subtle part.

### 2026-12-18 · Phase 7 · Two different dates: publication cutoff vs event cutoff
- **Decision:** The board's timeline date (`as_of`) filters *sources* by publication date, inside each retriever before fusion. A date in the question ("before 23 November 2026") is an *event* cutoff: all sources stay, and the model is told the cutoff.
- **Alternatives:** Treat question dates as publication filters (the first version).
- **Why:** q19's answer (the board's 17 Nov refusal to reinstate) is only reported in articles published after 23 Nov. A publication filter made it unanswerable. Post-filtering a ranked list also let later articles crowd out the pool, so the filter now runs inside BM25 and dense retrieval.

### 2026-12-18 · Phase 7 · Context: claims as sentences with their status; "charged" spelled out
- **Decision:** [K..] blocks render a claim with its status, source count, attribution, first-reported date, disputes and figure conflicts. Claims are ordered by priority: path hops, claims between named entities, claims evidenced by the retrieved chunks, then the neighbourhood (max 30). "charged" on a predicate other than CHARGED_IN renders as "charged: alleged in a charging document".
- **Why:** In two answers, "Megaspeed DIVERTED_TO China (charged)" was read as "Megaspeed is charged", which is not what the evidence says.

### 2026-12-18 · Phase 7 · Answer metrics with a sentence-level judge; caches for answers and judgements
- **Decision:** Answers are split into sentences, and the judge marks each factual sentence supported, partial or unsupported *by the blocks it cites*. The answer as a whole is judged correct, partial, incorrect or abstained against the gold note, plus a status-language check. Answers and judgements are cached by a hash of model, prompt and input.
- **Why:** Citation precision has to be per sentence to mean anything. Caching made the API limit survivable and makes reruns free.

### 2026-12-18 · Phase 7 · Month-only seed dates refined from the article text
- **Decision:** `refine_date` replaces a month-only date (which defaulted to the 1st) with the first full date in that month in the article's opening; `pin ingest --refine-dates` applies it to stored articles. It fixed one article: the Singapore PMO transcript, 1 Nov → 24 Nov 2026. Its 9 chunks were re-extracted, and the graph went from 110 to 109 threads (board check still 19/20).
- **Why:** The transcript mentions Huang's reinstatement (23 Nov), so dating it 1 Nov put later facts early on the timeline. Two other month-only articles (DCD, Tom's Hardware) have no date in their text and keep the 1st, listed under open gaps.

### 2026-12-18 · Phase 8 · The investigator: a plain loop with control tools and code-enforced steps
- **Decision:** One tool-use loop (`yarn/agent/loop.py`) over 6 read-only data tools and 3 *control* tools (`record_plan`, `record_hypothesis`, `submit_draft`). The loop refuses a draft until a hypothesis is recorded and at least one data-tool call has followed it (the disconfirmation step). A separate verifier call checks every sentence against the text of the ids it cites. Unsupported sentences go back to the agent for one revision, and any still unsupported are removed. Budget: 12 data-tool calls, 400k tokens, 180 s.
- **Alternatives:** Prompt-only steps; a planner/executor pair of agents; an agent framework (excluded by §2).
- **Why:** In the first run the agent skipped the hypothesis and the denial search, though the prompt asked for both. Steps that matter for trust are enforced in code; steps that only help the model are left to the prompt. The control tools also make the trace streamable as typed events.

### 2026-12-18 · Phase 8 · Cypher guardrails: regex + read transaction + LIMIT + timeout
- **Decision:** `cypher_read` rejects write clauses by regex (CREATE, MERGE, DELETE, DETACH, SET, REMOVE, DROP, LOAD CSV, FOREACH, and CALL except index queries), then runs inside `execute_read` with a 5 s transaction timeout, and appends or lowers a LIMIT of 50.
- **Why:** Two independent layers: the server itself refuses writes in a read transaction. Guardrail tests check the regex on text only. No write query is ever sent to the database, not even in tests.

### 2026-12-18 · Phase 8 · Citations: raw ids, normalised, grouped per line
- **Decision:** The agent cites raw chunk ids and claim ids (`[a_…_c004]`, `[cl_…]`), not per-call numbers. Citations written after a full stop are moved inside it. A sentence with no citation borrows those of the next cited sentence in the same line.
- **Why:** Ids are stable across tool calls and map straight to the board and the reader. The grouping rule fixed a real loss: "**Chang, 53, Taiwan citizen.** He was a manager [id]" had its name lead-in dropped as uncited.

### 2026-12-18 · Phase 8 · Entity references resolve to whole canonical names first
- **Decision:** `resolve_entity` tries the id, then exact alias, then a prefix of a canonical name, then n-gram linking.
- **Why:** "United States v. Liaw" n-gram-linked to the *person* Liaw. The agent then missed Sun's guilty plea, which sits on the case card.

### 2026-12-18 · Phase 9 · Demo corpus = the five justice.gov releases
- **Decision:** `demo/` holds the clean text, chunks, cached extractions, mentions and entities of the five justice.gov documents, built by `scripts/build_demo.py`. Claims, edges, indexes and embeddings are rebuilt by `pin load`. `YARN_DATA` selects the corpus.
- **Alternatives:** A synthetic corpus. Committing a graph snapshot. Including the Singapore and Malaysia government pages.
- **Why:** §11 asks for public-domain US government documents only. US federal works are public domain (17 U.S.C. §105); Singapore and Malaysia government works are not, and Nvidia's 8-K exhibit is Nvidia's text. Rebuilding downstream outputs in CI tests the graph builder itself.

### 2026-12-18 · Phase 9 · Eval gate on demo nDCG@10, every config, tolerance 0.03
- **Decision:** `scripts/ci_eval.py` scores all five retrieval configs on the demo corpus with the existing gold labels restricted to demo chunks (12 questions, 81 labels). It fails if any config drops more than 0.03 below `eval/baseline.json`.
- **Why:** No LLM calls, deterministic. 0.03 is one question's ranking changing visibly (0.36 / 12). Gating every config catches trade-offs.

### 2026-12-18 · Phase 9 · CPU-only torch on Linux (dependency change)
- **Decision:** Listed `torch>=2.4` as a direct dependency (it was already transitive via sentence-transformers) with a uv source pointing Linux at the PyTorch CPU index. macOS keeps PyPI.
- **Why:** The Linux lock pulled 19 CUDA packages (several GB) into the Docker image for models that run on CPU. uv only applies sources to direct dependencies.

### 2026-12-18 · Phase 9 · Configuration stays in data/ whatever YARN_DATA says
- **Decision:** `seed_sources.yaml`, `aliases_extra.yaml` and `fixtures/` are always read from `data/`. Removed their stale lines from `.gitignore` (both files were already tracked).
- **Why:** They're hand-written configuration, not corpus. The first demo eval crashed looking for `demo/aliases_extra.yaml`.

### 2026-12-18 · Phase 9 · Compose: app service, overridable ports, default local password
- **Decision:** Added the `app` service (Dockerfile build, `pin load` then uvicorn). Ports (`YARN_PORT`, `NEO4J_HTTP_PORT`, `NEO4J_BOLT_PORT`) and the Neo4j password have defaults.
- **Why:** "A fresh clone runs with `docker compose up`" means no `.env` setup. Port 8090 was taken on the test machine.

### 2026-12-18 · Phase 10 · Leiden (modularity, seed 42) on source-weighted entity pairs
- **Decision:** One undirected edge per entity pair, weight Σ(1 + log2(1 + sources)) over its YARN threads. Plain modularity partition (γ = 1), seed 42. Stability over 10 seeds stored with the result.
- **Alternatives:** Louvain. Status-weighted edges. γ = 0.5 / 1.5 / 2.0.
- **Why:** Leiden guarantees connected communities (§6 lists leidenalg). Status measures truth, not connection. γ = 1 had the highest modularity (0.539) and gives the three story threads with the separate DOJ cases apart. NMI vs seed 42: 0.954 mean, 0.872 worst.

### 2026-12-18 · Phase 10 · Summaries for communities of ≥ 3 entities, small ones pooled
- **Decision:** 6 summaries plus 1 pooled "smaller threads" summary, written from claim lines with a claim id per sentence, cached by hash. `pin communities` writes `data/processed/communities.json`.
- **Why:** Five 2-entity communities would each get a one-line summary. Pooling costs one call.

### 2026-12-18 · Phase 10 · Global Ask = map (per community) → reduce → Chapter 8 verifier
- **Decision:** `POST /ask {scope: "global"}`. Map calls score relevance (0–100) and return points with claim ids, filtered in code to the community's own claims. Communities scoring ≥ 20 feed the reduce call. The verifier checks each sentence, and unsupported sentences are pruned. `_prune` now also removes uncited sentences that borrowed a dropped sentence's citations.
- **Why:** GraphRAG global search in miniature, with the same verification as the agent. Pruning borrowers keeps every remaining sentence supported, at some recall cost (measured in Chapter 10).

### 2026-12-18 · Phase 10 · Dependencies: python-igraph, leidenalg
- **Decision:** Added both to the main dependencies.
- **Why:** §6 lists them for Phase 10. They're small (wheels for macOS and Linux), and the API imports them only lazily when communities are built.

### 2026-12-18 · Book · One PDF for a colour e-reader
- **Decision:** `scripts/book/build_book.py` builds the PDF. The chapters go to one Markdown file, plus a code-tour appendix cut from the source with `ast`. Pandoc turns that into HTML, and Chromium (the web app's Playwright) renders it with Mermaid diagrams as SVG. Pages are 157 × 209 mm (the Boox Note Air's 3:4 screen) in Charter, with e-ink-dark colours. Diagrams are switched to top-down for portrait pages. `mermaid` is the only new npm package, in `scripts/book/package.json` and kept out of the web app.
- **Alternatives:** LaTeX/typst (not installed); weasyprint (no JS, so no Mermaid).
- **Why:** Every tool was already on the machine. Cutting code from the source means the appendix can't drift from the code. Rendering the book also found 4 Mermaid syntax errors in the chapters, which GitHub would have shown as broken diagrams; they're now fixed.

### 2026-12-18 · UI · Redesign of the board (replaces the corkboard look)
- **Decision:** Dark graph canvas. Entity type shown by colour + shape + icon. Node size = √mentions, thread width = √sources. Labels sized in screen pixels and placed greedily by importance without overlaps. A small hand-written force simulation runs while dragging (`web/src/physics.ts`). Hover fades everything outside the neighbourhood. The search field and its submit button are one control, and the button names the action (Search / Ask / Investigate). Dark theme by default. Font: Manrope via `@fontsource-variable/manrope`, replacing `@fontsource/special-elite`.
- **Alternatives:** Keep the corkboard and enlarge the cards (more overlap). `cytoscape-cola` or `d3-force` for live physics (a new dependency for about 100 lines of visible code).
- **Why:** User feedback after first use: labels too small, types indistinguishable, only one weak magnitude, cluttered, dated look, unclear where to submit. §3's corkboard styling is superseded by this entry; its rules on content (no photos, status on every thread, sources one click away) are unchanged.

## Site · A static snapshot for GitHub Pages (2026-12-21)

- **Decision:** the public site is a read-only snapshot. `scripts/build_site.py` writes every API response the app can ask for as JSON (27 dated graph snapshots, articles, entities, edge evidence, communities) and records a fixed list of example queries for the six modes; the app, built with `VITE_STATIC=1`, reads those files (`web/src/api.ts`). Free-text queries are not answered online.
- **Alternatives:** host the API and Neo4j somewhere (costs money, exposes the LLM key to public traffic); search in the browser over the chunks (would publish full article text).
- **Why:** GitHub Pages serves files only, and a public page must not be able to spend LLM credits: the snapshot makes zero model calls. §5 holds: only the five justice.gov documents (US federal works) keep their text; other sources appear as the quoted sentences behind each claim, a 300-character passage excerpt in recorded results, and a link.
- **Also:** entity cards now explain court-paper placeholders ("Company-1") and unnamed descriptions ("Chinese entities") instead of leaving them bare; resolver notes in alias-table descriptors are no longer shown; an (i) button explains the six modes.

## Corpus · Widened discovery to about 150 headlines (2026-12-21)

- **Decision:** GDELT discovery now runs 14 queries (was 5), keeps results from earlier runs (GDELT only searches a rolling window), accepts a longer list of established outlets (`extra_allow` in `data/seed_sources.yaml`), and takes a discovered article only if its headline matches the story (`discover.RELEVANT`). Result: 187 articles, 164 distinct headlines (was 82 and 70).
- **Alternatives:** accept every discovered domain that is not blocked (lets in aggregators and partisan sites); hand-pick URLs by web search (slow, not repeatable).
- **Why:** over half the threads rested on one source. More independent outlets is what raises corroboration; the headline filter keeps market round-ups out. Paywalled outlets stay metadata only, robots.txt and the 1 request/second limit are unchanged.
- **Not redone:** the book's numbers and the Phase 5, 7 and 8 evaluations describe the 82-article corpus. The gold labels were made for that corpus and need relabelling before the evals mean anything on the larger one.

## Site · Search runs in the browser (2026-12-21)

- **Decision:** on the static site, Keyword, Semantic and Hybrid accept any query. The build exports the BM25 inverted index and the chunk embeddings; `web/src/localSearch.ts` reimplements BM25 and RRF, and embeds the query with the same model as the pipeline (bge-small-en-v1.5, quantised, via transformers.js). Online Hybrid is BM25 + dense fused by RRF; the cross-encoder reranker and the graph boost run only in the local app.
- **Dependency added:** `@huggingface/transformers` (web). It is loaded only when Semantic or Hybrid is first used, and downloads the 34 MB model from the Hugging Face hub into the visitor's browser. The query is embedded locally and is not sent anywhere.
- **Alternatives:** recorded searches only (what the first version did); a hosted search API (cost, and a key exposed to public traffic).
- **Why:** search needs no LLM, so it can be live at zero cost. §5 holds: term counts and vectors are published, not article text; each hit shows a 300-character snippet.
- **Ask, Global and Investigate stay recorded:** they need an LLM, and a public page must not be able to spend credits.

## Evaluation · Rerun on the 164-headline corpus, and an Evaluation page (2026-12-21)

- **Decision:** reran all three evaluations on the larger corpus. The judge graded the 566 newly pooled question-passage pairs (1,651 labels in all), so judged@10 is 1.00 again. Results: nDCG@10 for the full stack 0.750 (was 0.800 on 82 articles); answers: citation precision 0.93 (0.88), 23/26 correct (22/26), 4/4 abstentions; agent: 2/5 tasks passed, mean checklist coverage 0.66 (3/5 and 0.84).
- **Reading it:** search scores fell for every method because there are 2.5 times more passages, so more relevant ones to find per question and more distractors; the ordering of the methods is unchanged. The agent got worse: with more material it stopped after 5 to 7 tool calls and missed checklist items. That is a real regression to work on, not noise.
- **Page:** `yarn/evaluation/report.py` builds one JSON report (newest run of each kind, plus the 82-article runs as the comparison); `GET /eval` serves it and the static build writes it to `data/eval.json`. `web/src/Evaluation.tsx` explains the gold set, pooling and each metric in plain language next to the numbers. The agent comparison uses the default-budget run `agent_2026-12-18T082833`, not the forced-exploration experiment.
- **Not redone:** the parameter sweeps in Chapter 5 and the book's tables still describe the 82-article corpus.

## UI · Semantic zoom (2026-12-21)

- **Decision:** node size and thread width on screen grow as zoom^0.4, not zoom^1 (`zoomScale` in `Board.tsx`), relative to the zoom at which the board fits.
- **Why:** with 137 nodes, zooming in only magnified the clutter. Now it pulls a cluster apart, and labels (already sized in screen pixels) get room to appear.

## Evaluation · Gold set doubled to 60 questions (2026-12-22)

- **Decision:** added q31 to q60 to `eval/gold.yaml`, in the same six kinds and proportions (12 exact name, 12 paraphrase, 12 multi-hop, 8 temporal, 8 conflict, 8 unanswerable). The first 30 stay verbatim from the spec.
- **How they were written:** after the system existed, from the spec's case facts and the ingested sources, about people and events the first set does not touch (Tim Teter, Tan Yong Pong, Aivres and Inspur, Swiftdata and the Entity List, Kang Wei, Alibaba, the end of the Singapore inquiry, the related prosecutions). Each reference note was checked against the passages; each unanswerable question was checked to have no answer in the corpus. Alternative: have a model draft them. Rejected: the questions are the measuring stick, so they are written and checked by hand, and only the grading is delegated.
- **Results (164 headlines, 738 passages, 2,829 grades):** full-stack nDCG@10 0.712 on all 52 answerable questions: 0.750 on the original 26 (unchanged from the last run) and 0.674 on the added 26. On the added set the reranker and graph boost add nothing over keyword + semantic (0.671), and on added multi-hop questions the graph boost lowers nDCG from 0.58 to 0.47. Answers: 44 of 52 correct, 4 partial, 4 wrong (all four on added questions: the answer said the sources lacked a fact they contain), 8 of 8 abstentions, citation precision 0.935.
- **Reading it:** the original set flattered the system a little. The added questions ask about entities with few mentions and few threads, where the graph has little to boost and retrieval misses the one passage that matters. That is the next thing to work on.
- **Agent eval not rerun:** its five tasks do not use the gold questions, so the run of 2026-12-21 stands.
- **CI:** the demo corpus now has relevant passages for 25 questions (was 12), so `eval/baseline.json` was rebuilt in a throwaway Neo4j container holding only the demo corpus.
- **Page:** the Evaluation page shows the all-question numbers, with bars splitting each measure into the original and the added questions (`original` and `added` in `yarn/evaluation/report.py`).

## Retrieval · Dense search ignores chunks that are no longer in the corpus (2026-12-22)

- **Problem:** `pin load` merges and never deletes Article or Chunk nodes, so nine chunks from two articles dropped by a later ingest were still in Neo4j's vector index. A new gold question ranked one of them and search raised a KeyError.
- **Decision:** `dense_search` fetches 20 extra hits and skips ids that are not in `chunks.jsonl`. Alternative: delete stale nodes in `load_corpus`. Not done here: it is a destructive change to the loader and deserves its own test; the filter is safe either way.


### Book · Rewritten from the evaluations on the larger corpus (2026-12-22)

- **Decision:** Chapters 5, 7, 8, 9 and the retrospective now report the 60-question evaluations on the 164-headline corpus, next to the first-corpus results. The overview explains the two corpora. Chapters 1 to 4, 6 and 10 keep their build-time counts.
- **Alternatives:** Rewrite every chapter's counts for the larger corpus; or replace the old results without keeping them.
- **Why:** Chapters 1 to 4 describe a build whose costs and counts were measured once; restating them would need a second full write-up of extraction and resolution. Keeping old and new results side by side shows which conclusions changed (the reranker, where the graph step helps, the effect of λ), which is the main finding.
- **Also:** `pin eval --no-judge` was rerun with sweeps (`eval/results/2026-12-22T185202.json`; no LLM calls) so Chapter 5's sweep tables and bootstrap come from the larger corpus. The agent's `min_tools` experiment and the judge-noise runs were not repeated and are labelled as first-corpus results.
