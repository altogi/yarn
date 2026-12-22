# 99 · Retrospective

Ten chapters built Yarn, from a seed list of URLs to an agent and a story-wide summariser. This last chapter steps back:

- what the whole thing amounts to, in numbers;
- what I'd do differently;
- what production would need;
- where Yarn sits among graph-and-language ideas it didn't build;
- how each part maps to the job description.

## The whole thing, in numbers

The build was measured on a first corpus of 82 articles with 30 gold questions. Afterwards the corpus was doubled and so was the gold set, and everything was measured again. Both are shown, because the difference between the columns is the most important result in the book.

| | First corpus, as built | Larger corpus, remeasured |
|---|---|---|
| Corpus | 79 articles with text (67 originals, 12 syndicated copies), 3 paywalled metadata records, 288 chunks | 184 articles with text (161 originals, 23 syndicated copies), 3 paywalled metadata records, 738 chunks; 164 headlines |
| Graph | 102 entities, 154 claims, 109 YARN threads, 489 supporting quotes | 191 entities, 269 claims, 191 YARN threads, 1,064 supporting quotes |
| Expected board (§4.3) | 19/20 edges with exact status | 18/20 |
| Gold set | 30 questions (26 answerable), 1,085 graded labels | 60 questions (52 answerable), 2,829 graded labels |
| Retrieval, nDCG@10 | BM25 0.689 → dense 0.723 → hybrid 0.762 → reranked 0.789 → graph-aware 0.800 | BM25 0.620 → dense 0.630 → hybrid 0.702 → reranked 0.699 → graph-aware 0.712 |
| … original 26 questions / added 26 | | graph-aware 0.750 / 0.674; hybrid 0.732 / 0.671 |
| Ask | 30 questions: citation precision 0.88, coverage 0.65, abstention 4/4, status 29/30; 22 correct, 4 partial, 0 incorrect | 60 questions: citation precision 0.94, coverage 0.68, abstention 8/8, status 59/60; 44 correct, 4 partial, 4 incorrect |
| Investigate (5 tasks) | 3/5 succeed, checklist coverage 0.84, status 5/5 | 2/5 succeed, checklist coverage 0.66, status 4/5 |
| Global Ask | "Main threads" answered with 25 cited claims across all three threads; local Ask missed one | communities rebuilt; the comparison was not remeasured |
| LLM spend | 977 calls, **$16.31** at list prices | 1,100 more calls, **$12.74**: extraction $3.91, labels $2.52, answers and their judge $1.86, agent $2.65, communities $1.50, resolution $0.29 |

Code, at the end: about 7,600 lines of Python, 2,500 of TypeScript, 73 tests (59 test functions, some parametrised), CI with an eval gate. Whole project: 2,077 LLM calls, **$29.05**.

The cheapest part of the build was the part everything depends on: extraction, at $2.67 for 288 chunks. The most expensive was *measuring*: labels, judges and evaluation runs cost more than building.

## What the second measurement showed

Three things, in order of how much they should change what you believe.

**The last two retrieval steps didn't hold up.** On the first corpus, reranking and the graph boost took hybrid search from 0.762 to 0.800, and Chapter 5 kept both. On the larger corpus and the larger gold set they take it from 0.702 to 0.712. The reranker alone is a coin flip (26 wins, 25 losses) for 60 times the latency. Only one step in the whole stack is solid on both measurements: combining keyword and semantic search.

**The first test flattered the system by about 0.08.** The tuned stack scores 0.750 on the 26 questions its settings were chosen on, and 0.674 on 26 questions written afterwards. Same corpus, same day, same code.

**More sources made the answering layers worse, not better.** Ask gave its first wrong answers (4 of 52), all of them wrong abstentions, and three of the four because the passage with the answer wasn't in the top 10. The agent's checklist coverage fell from 0.84 to 0.66 with no change to the agent. The graph grew too: more entities, more hubs, more paths between any two names, and less signal in each. Everything downstream of retrieval inherits its misses, and a bigger corpus means more misses unless retrieval improves with it.

What did hold: citation precision (0.88 → 0.94), abstention on unanswerable questions (8/8), status language (59/60), and no invented citation in any run. The system got less complete on the larger corpus. It did not get less honest.

## What I'd do differently

**Make status a first-class type earlier.** Status words ("charged", "admitted") appear in extraction (Ch. 3), derivation (Ch. 4), context lines (Ch. 7), prompts (Ch. 7–8), the judge (Ch. 7) and the verifier (Ch. 8). Each place re-states the rules in prose. The "charged on a non-defendant" bug (Megaspeed `DIVERTED_TO` China, labelled *charged*) came from one stage using the word differently from the others. A single module would help: one enum, its English verbs, its licensing rules (which evidence can support which status), and the predicate it may appear with. Every prompt would render from it.

**Split "charged" from "alleged in a charging document".** Related to the above. An indictment *charges* defendants and *alleges* facts about others. The data model has one status for both, and the context code patches it at render time. A separate `alleged_in_charges` status would have been cleaner from Phase 3.

**Hold out part of the gold set.** λ (graph boost), hop count and fusion choice were tuned on the same 26 questions they're reported on. With so few questions a split is painful, but even a 20/6 split would have turned "0.800" from a tuned number into an estimate. The 26 questions added later did that job after the fact, and the estimate was 0.674.

**Grow the gold set with the corpus, and before trusting a small effect.** Three of Chapter 5's conclusions (the reranker fixes the order, the graph helps multi-hop questions, λ barely matters) were fair readings of 26 questions and wrong on 52. Each came with a caveat about sample size. A caveat doesn't stop a default from shipping.

**Tell the reader when an abstention might be a search failure.** "No source names who was responsible" reads as a fact about the sources. Four times it was a fact about the top 10. An answer that abstains should say how much it looked at, and the app should offer a wider search before accepting "not in the sources".

**Measure the judge before trusting it.** Chapter 7 found that re-judging identical answers moved precision by 0.044. That should have been measured in Chapter 5, before any comparison was reported. Every judged metric should come with its judge-noise interval, and with judge-vs-human agreement on a sample (only a 10-label spot check was done).

**Entailment, not just quote existence.** Extraction verifies that every quote is an exact substring of its chunk, and that the quote's wording licenses the status. It doesn't verify that the quote *says* the relation. A 20-claim spot check found 3 weak claims. The Chapter 8 verifier, which reads a sentence against its source, is the missing component. It should run at extraction time too.

**Design the demo corpus on day one.** Chapter 9 found that hand-written configuration was read through the same path switch as the corpus, and that tests assumed the full corpus. With `YARN_DATA` from Phase 0, every test and script would have been written against two corpora.

**Completeness checks for the agent.** The running question's brief lost its key link (Alice Huang as a Megaspeed executive) during revision. The verifier checks that what's written is supported, not that what's needed is written. The hypothesis named a path. A check that every edge of that path appears in the brief, or is explicitly dropped, is cheap and would have caught it.

## Production hardening

What a real deployment for analysts would need, roughly in order:

1. **Incremental ingestion.** Everything is keyed by content hash, so new articles cost only their own extraction. But resolution re-runs globally, and `pin load` rebuilds claims from scratch. Production needs incremental resolution (match new mentions against existing entities, adjudicate only new candidate pairs) and versioned graph builds that can be diffed and rolled back.
2. **Human review where it matters.** Merges of people (Alice Huang ≠ Jensen Huang) and any status upgrade to `pleaded_guilty` or `convicted` should go to an analyst queue before they reach the board. The resolution log and the rejected-claims file already record the reasons, so a review UI is mostly presentation.
3. **Source monitoring.** Seed list plus GDELT is a one-off. Production would watch sources: court dockets (PACER/CourtListener), BIS Entity List updates, ministry press pages and newswires. Each would have a fetch policy (robots.txt, rate limits, paywall rules) enforced in one place, as Chapter 1's fetcher does.
4. **Evaluation as a service.** The CI gate covers retrieval on a tiny public corpus. Answer and agent evals cost money, so they'd run nightly on a sample, with results tracked over time and alerts on drops beyond judge noise. Regressions should be investigated per question, not just per mean.
5. **Cost and latency budgets per request.** The agent already has a token, tool-call and time budget. Ask and Global need the same, and the app should log cost per request and alarm on spend per hour (the LLM usage log already has the fields).
6. **Security.** Read-only Cypher is guarded three ways. In production the graph would also sit behind a read-only database user. Tool outputs going back to the model would be treated as untrusted: they're news text and could contain instructions. The agent's tools can't write or fetch the web, which limits what injected text could do.
7. **Multi-tenancy and audit.** Who asked what, which sources the answer used, and which model version produced it. Answers already carry citations and the cache key records prompt and model version, so keeping them is mostly storage.
8. **Scale.** Each chapter's drill question 5 names what breaks first at 100×. The common thread: in-memory structures (the `Store`, the BM25 index, rendering all neighbourhood claims into a prompt) must become queries, and prompts must rank and aggregate rather than list.

## Where Yarn sits among graph ideas (§14)

### Graph-aware RAG: what Yarn builds

A graph extracted from text by an LLM, used at query time in three ways:

- **entity linking**: which nodes does the question mention;
- **neighbourhood and path expansion**: claims around and between those nodes, and the passages that support them (Ch. 5's boost, Ch. 7's [K] lines);
- **structured evidence**: every edge keeps its quotes, sources and status, so an answer can cite a claim, and a claim leads back to sentences.

The graph is not just a retrieval aid here. It's the product: the board *is* the graph.

### Microsoft GraphRAG: built in miniature in Chapter 10

Edge et al. (2024) run Leiden over an LLM-extracted entity graph, write a summary per community (hierarchically, at several levels), and answer in two modes:

- **local** search over an entity's neighbourhood, close to Yarn's Ask;
- **global** search that map-reduces over community summaries, Yarn's Global mode.

Chapter 10 does one level, with 7 summaries. The full system recurses: communities of communities, summaries of summaries. Global search can then start at the top and descend. What Yarn adds is status and citation discipline. GraphRAG's summaries are prose; Yarn's cite claim ids, and a verifier checks them.

### Graph Language Models: an idea, not built

Plenz and Frank (ACL 2024) ask: why flatten a graph into text ("Shao ACTED_FOR Megaspeed (charged; 5 sources)") for a model that then has to rebuild the structure from tokens? A **Graph Language Model** starts from a pretrained transformer language model and changes how it reads input.

- Positional encodings and attention follow the **graph's** shape. A token attends along edges, and the distance between tokens is their distance in the graph, not in a sequence.
- Because it begins from language-model weights, it still understands the node and edge *labels* as language.

The result reads structure directly and generalises better on graph reasoning tasks, especially when the graph is larger than anything a flattened prompt could hold.

For Yarn, the obvious use would be the claim graph around a question, encoded directly instead of as 30 [K] lines. Nothing was built: it needs training, and the frontier API models we use only take text. The idea is worth knowing because our flattening has a cost we measured. Chapter 7's context put the right claims at positions K12–K25, behind weaker ones, because a list has an order and a graph doesn't.

### GNNs and graph embeddings: leads, never evidence

**node2vec** (Grover and Leskovec, 2016) learns a vector per node from random walks, so nodes with similar neighbourhoods get similar vectors. **TransE** (Bordes et al., 2013) learns vectors for entities *and* relations, so that subject + relation ≈ object. A missing triple can then be scored: does Shao + `ACTED_FOR` land near some company? **GNNs** (graph neural networks) learn node representations by passing messages along edges. All three can do **link prediction**: score edges that aren't in the graph but plausibly should be.

For an investigator that's a lead generator. "Entities with Megaspeed's neighbourhood pattern also tend to have a Malaysian subsidiary; check whether this one does." Two rules apply.

- **A predicted link is never evidence.** It has no source sentence, no status and no citation. In Yarn's data model it couldn't be a YARN edge at all, because every edge needs a supporting quote. It would be a separate, clearly marked suggestion ("worth checking"), outside the board's claim language. It would never reach an answer.
- **At this size it's not worth it.** With 102 entities and 109 edges, there's too little structure to learn from. A production-sized graph (millions of companies, ownership and trade links) is where embeddings earn their keep: entity resolution across languages, finding similar networks, and ranking which companies an analyst should look at next.

## How Yarn maps to the job description

The role: Senior Data Scientist, Agentic Systems, at a company selling sanctions, export-control and financial-crime risk intelligence.

| The job asks for | Where it is in Yarn | Chapter |
|---|---|---|
| Production RAG systems | Ask: retrieval, context assembly, cited answers, abstention, citation checks, caching, API | 7 |
| Agentic systems | Investigate: plain tool-use loop, control tools, guarded tools, budgets, verifier, SSE streaming | 8 |
| BM25 | Own implementation matching `bm25s` on 10/10 queries; k1/b sweeps; stemming | 2, 5 |
| Vector search | bge-small embeddings in Neo4j's vector index; instruction prefix ablation | 5 |
| Hybrid retrieval | RRF (k = 60) vs. weighted fusion | 5 |
| Reranking | bge-reranker-base cross-encoder; latency cost measured | 5 |
| Retrieval evaluation | Gold set, pooled LLM-graded labels, nDCG/MRR/Recall@10, judged@10, bootstrap CIs, CI gate | 5, 9 |
| Graph-aware retrieval | Entity linking, path expansion, graph boost (λ), path chunks | 5 |
| Graph databases | Neo4j: schema, constraints, full-text and vector indexes, read-only guarded Cypher | 2, 4, 8 |
| Knowledge graphs in search and agents | LLM extraction with verified quotes, entity resolution, status-aware claims; graph tools for the agent; communities | 3, 4, 8, 10 |
| Evaluation frameworks | Retrieval eval, answer eval (sentence judge), agent eval (checklists), judge-noise measurement | 5, 7, 8 |
| APIs | FastAPI: a §10 contract, SSE streaming, typed bodies | 6, 8 |
| Docker | Multi-stage image, CPU-only torch, compose with healthchecks | 9 |
| CI/CD with GitHub Actions | Lint, tests, demo-corpus load, eval gate on nDCG@10 | 9 |
| Domain: export controls and sanctions | The whole corpus: ECRA charges, BIS investigations, diversion through third countries, front companies, end-user deception | 1–10 |

Three things in the domain column matter more than any technique.

- **Status discipline.** Risk intelligence that states an allegation as fact is a legal liability. Yarn never upgrades a status. It keeps attributions and makes denials first-class, and every layer measures status language: 59/60 answers, 4/5 briefs on the latest runs.
- **Provenance.** Every claim leads to quotes, every quote to an offset in a source, every source to an outlet and date. A customer can audit any line.
- **Honest gaps.** Abstention (8/8), open questions in briefs, and "Open gaps" in PROGRESS. A risk product's credibility depends on saying what it doesn't know.

## Final interview drill

1. **Walk me through Yarn in two minutes.** *News on one story → chunks → LLM extraction with quote verification → entity resolution → a claim graph where every edge has a status and its sources → hybrid, graph-aware retrieval (nDCG@10 0.62 → 0.71 on 52 questions) → cited answers, an agent with a verifier, and community-based global answers → an interactive board UI, CI with an eval gate, Docker. About $16 of LLM calls to build, $29 including a second, larger measurement that changed three of my conclusions.*
2. **What was the hardest problem?** *Keeping status honest across stages. The model, the context renderer, the judge and the verifier all had to treat "charged", "alleged" and "admitted" the same way. The one remaining status slip came from data, not the model. In hindsight: one status module everything renders from.*
3. **What would you build first in the role with this experience?** *An evaluation harness before features: a gold set from analysts' real questions, graded labels, a judge measured against analysts, and judge-noise intervals. Every chapter here improved once measurement existed, and several "improvements" turned out to be noise or regressions (forcing more agent tool calls lowered coverage; the reranker stopped helping once the test doubled).*
4. **Where would you not use an LLM?** *Where a deterministic method is checkable: BM25, fusion, quote verification (exact substring), status derivation (max over evidence), the Cypher guard, community detection. LLMs do reading (extraction, adjudicating hard merges, answering) and nothing they do is trusted without a check.*
5. **What breaks first at 100 times the data?** *Per chapter: BM25's in-memory index, the claim context budget, the agent's tool outputs, the per-pod `Store`, the map step over communities. The common fix is the same: turn "load everything and list it" into "query, rank, aggregate". The common risk is also the same: evaluation sets stop being representative, so they have to grow with the corpus.*
