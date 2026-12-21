# 05 · Hybrid retrieval, and measuring it

## Where we are

[Chapter 2](02-bm25.md) built keyword search, and [Chapter 4](04-graph.md) built a graph of who did what, with a status and a source on every edge. They don't yet talk to each other, and nothing has said how good any of this search is. "Looks right on three queries" is how most search systems ship. This chapter adds three retrievers and builds the yardstick that tells us whether each one earns its keep.

## What this chapter adds

```mermaid
flowchart LR
  Q[question] --> B[BM25<br/>top 50]
  Q --> D[dense · bge-small<br/>Neo4j vector index · top 50]:::new
  B --> F[RRF fusion]:::new
  D --> F
  F --> R[cross-encoder rerank<br/>bge-reranker-base]:::new
  Q --> L[link entities]:::new --> N[YARN neighbourhood<br/>+ shortest paths]:::new
  N -->|path evidence| R
  N -->|boost| S["final = σ(rerank) + λ·boost"]:::new
  R --> S --> T[top 10]
  subgraph eval [evaluation]
    G[gold.yaml · 30 questions] --> P[pool top 20 of 6 retrievers]
    P --> J[REASON_MODEL grades 0/1/2<br/>1,085 labels]
    J --> M["Recall@10 · MRR · nDCG@10 · p50"]
  end
  class eval new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### Why one retriever isn't enough

BM25 matches words. Ask *"When did American authorities first start looking into the Singapore cloud firm?"* (q10), and the corpus says "Commerce", "Megaspeed" and "2024", none of which are in the question. BM25 scores nDCG@10 = 0.30 on it. A **dense** retriever embeds question and passage into the same 384-dimensional space, where "Singapore cloud firm" lands near "Megaspeed, a Singapore-based cloud computing company". It scores 0.51. The reverse also happens: dense scores 0.20 on *"Operation Gatekeeper Nvidia GPUs seized"* (q04), because an operation name is just a rare token, which is exactly what BM25 is good at (0.55).

By question type (nDCG@10):

| | exact_entity | paraphrase | multi_hop | temporal | conflict |
|---|---|---|---|---|---|
| bm25 | **0.868** | 0.568 | 0.668 | 0.577 | 0.743 |
| dense | 0.787 | **0.685** | 0.664 | **0.740** | 0.759 |

Neither dominates, which is the whole case for hybrid search.

### Dense retrieval in Neo4j

Each of the 288 chunks (212 words on average, max 333, so everything fits bge-small's 512-token window) is embedded once with `BAAI/bge-small-en-v1.5`. The vectors are cached on disk by text hash and written to `Chunk.embedding`, where the `chunk_embedding` **vector index** (cosine, 384 dimensions) serves `db.index.vector.queryNodes`. Keeping vectors in Neo4j means a single store holds text, vectors and graph. The query and the YARN neighbourhood are one round-trip apart.

**The query instruction.** bge v1.5 was trained with queries prefixed by *"Represent this sentence for searching relevant passages: "* and passages left bare. Measured on the gold set: with the instruction nDCG@10 0.723 / MRR 0.819, without it 0.696 / 0.710. That's an 11-point MRR gain for one string. Asymmetric retrieval models need the asymmetry.

### Fusion: why ranks, not scores

For q01 the top three BM25 scores are 8.53, 7.03, 6.91; the top three cosine scores are 0.873, 0.860, 0.854. Adding them is meaningless: BM25's scale (unbounded, depends on query length and IDF) swamps cosine's (a narrow band near 0.85). **Reciprocal Rank Fusion** throws scores away and uses only ranks:

```latex
\mathrm{RRF}(d) = \sum_{\text{lists}} \frac{1}{60 + \mathrm{rank}(d)}
```

A chunk ranked 1st by one retriever and absent from the other gets 1/61 = 0.0164. A chunk ranked 2nd and 1st gets 1/62 + 1/61 = 0.0325. Agreement wins, and k = 60 keeps one list's top hit from dominating. What happens with scores instead:

| Fusion | nDCG@10 |
|---|---|
| raw scores, 0.5 / 0.5 | 0.710 (BM25 decides everything) |
| min-max normalised, α = 0.3 / 0.5 / 0.7 | 0.750 / **0.776** / 0.743 |
| **RRF, no parameters** | 0.762 |

Normalised weighted fusion *can* edge out RRF, but only at the right α, and that α was picked on the test questions themselves. Move it 0.2 either way and you lose more than you gained. That's what "needs calibration" means in practice. RRF is the default because it has nothing to tune.

### Reranking: reading the pair together

Bi-encoders (dense) embed question and passage *separately*, so they can be precomputed. A **cross-encoder** (`bge-reranker-base`) reads `[question, passage]` as one input and outputs a relevance logit. That's far more accurate, but nothing can be precomputed. So we run it only on the fused top 50. It costs ~1.1 s per query on an M-series GPU (MPS), against 18 ms for hybrid without it (~64×). Where it helps most is ordering: MRR goes 0.764 → 0.873, the first good answer moving up the list.

### The graph-aware step

The query's entities are linked (longest n-gram first, exact then fuzzy over every canonical name and alias: *"Sam Shao"* → Shuwei Shao, *"Huang Le"* → Alice Huang, *"Wally Liaw"* → Yih-Shyan Liaw). We take their 1-hop YARN neighbourhood, and each chunk's score becomes

```latex
\mathrm{final} = \sigma(\mathrm{rerank}) + \lambda \cdot \mathrm{boost},\qquad
\mathrm{boost} = \begin{cases}1 & \text{evidence for a claim in the subgraph}\\ 0.5 & \text{mentions a subgraph entity}\\ 0 & \text{otherwise}\end{cases}
```

For *connection* questions ("How is Jensen Huang connected to Sam Shao?"), the §7.6 shortest-path query runs too. Up to 3 evidence chunks per hop (strongest status first) join the rerank pool, even if neither retriever found them.

### Measuring: a gold set, pooled labels, and a model as judge

**Gold set.** 30 questions in six types (§12.1). Every one of the 26 answerable questions has at least one chunk graded "answers it", so none had to be dropped. The thinnest are q04 (Operation Gatekeeper: 1 such chunk) and q07 (why Megaspeed wasn't a direct Super Micro customer: 4). The 4 unanswerable questions wait for Chapter 7, where abstention is what gets measured.

**Pooling.** Nobody can grade 288 chunks × 26 questions. Instead, the top 20 from each of six retrievers (bm25, bm25_stem, dense, hybrid, hybrid_rerank, graph) are pooled, 1,081 question-chunk pairs, and only those are judged. The sweeps' top-10s were judged afterwards (4 new pairs). Everything outside the pool is assumed irrelevant. This is how TREC has worked since the 1990s.

**The judge.** `claude-opus-5-5` grades each pooled chunk 0 (irrelevant), 1 (related) or 2 (answers it), in batches of 15, with a one-line rationale and the question's reference answer as a hint. 1,085 labels: 333 × 2, 612 × 1, 140 × 0. 88 calls, 537k input / 63k output tokens, **≈ $3.43**.

**The biases this introduces:**

1. **Pool bias.** A retriever that finds good chunks *outside* the pool gets no credit. Here `judged@10` is 1.00 for every config, so no top-10 contains an unjudged chunk. But a future retriever (Phase 10) would need its own pooling pass.
2. **Judge bias.** The judge is an LLM grading passages that other models retrieved. It may favour fluent, on-topic passages and over-reward partial answers. It also saw the reference answer, so a passage that answers correctly with facts the reference omits may be under-graded.
3. **Self-preference.** The same model family will later *answer* from these passages (Chapter 7), so its idea of "answers it" and its answering behaviour are correlated.
4. **Tuning on the test set.** λ and every sweep below were chosen on these same 26 questions. There's no held-out split at this size. Treat the winning parameter as a hint, not a result.

**Spot-check** (`pin label` prints a fixed random sample of 10): all 10 grades looked defensible on reading. The one that looked wrong was q19 / `a_2a0a5f0c82cb_c005`, graded 2 for a chunk whose opening is about the Commerce entity list. Further down it says *"the board responded then that it did not intend to reinstate him"*, so the judge was right and my skim was wrong. The most arguable is q23: "billions of dollars' worth" was graded 1 (no specific figure), and a human might call that an answer to "how much".

### Metrics

- **Recall@10**: grade-2 chunks found in the top 10, out of min(#grade-2, 10). Capped, because q14 has 23 relevant chunks and no top 10 can hold them all.
- **MRR**: 1 / rank of the first grade-2 chunk. "How far does a reader scroll?"
- **nDCG@10**: graded gain 2^g − 1 (so "answers it" counts 3 × "related"), discounted by log2(rank + 1), normalised by the best possible ordering of the judged chunks.
- **p50**: median wall-clock latency over the 26 questions with all caches cleared (models already loaded).

## How it's built

| File | What it does |
|---|---|
| `yarn/retrieval/dense.py` | Embed (cached by text hash), write vectors to Neo4j, `dense_search` via the vector index |
| `yarn/retrieval/fuse.py` | `rrf`, and `weighted` (for comparison) |
| `yarn/retrieval/rerank.py` | Cross-encoder logits, cached per (query, passage) |
| `yarn/retrieval/graph_expand.py` | Entity linking, neighbourhood + boosts, connection paths |
| `yarn/retrieval/search.py` | One interface, all modes; `search_debug` returns every intermediate score |
| `yarn/evaluation/judge.py` | Pooled judging with a strict tool; `labels.jsonl`, human overrides in `labels_human.jsonl` |
| `yarn/evaluation/metrics.py` | Recall@10, MRR, nDCG@10, judged@10 |
| `yarn/evaluation/run.py` | `pin eval`: pool → judge → score → latency → sweeps → `eval/results/<ts>.json` |
| `scripts/phase5_report.py` | Paired bootstrap, fusion comparison, judge cost |

`pin search "…" --mode graph --debug` shows the pipeline per hit:

```
debug: {"linked": {"e_f7909bc55474": "jensen huang", "e_ae9491d78dd0": "sam shao"}, "subgraph_entities": 7}
  path: Alice Huang -PERSONAL_RELATIONSHIP_WITH-> Jensen Huang (reported) | Alice Huang -EXECUTIVE_OF-> Megaspeed International (confirmed_by_party) | Shuwei Shao -ACTED_FOR-> Megaspeed International (charged)
 3.   0.810  a_6c5502b0ff7a_c000  Al Jazeera, 2026-11-09
      bm25_rank=None  dense_rank=22  rrf=0.0122  rerank=0.449  boost=1.0
```

Hit 5 of that query had `bm25_rank=None dense_rank=None`: neither retriever found it. It entered through a path hop.

## The results

Run with `uv run pin eval` (λ = 0.1, 1 hop; 26 answerable questions; `eval/results/2026-12-17T180510.json`):

| config | Recall@10 | MRR | nDCG@10 | judged@10 | p50 ms |
|---|---|---|---|---|---|
| bm25 | 0.551 | 0.809 | 0.689 | 1.00 | 0.1 |
| dense | 0.559 | 0.819 | 0.723 | 1.00 | 15 |
| hybrid | 0.644 | 0.764 | 0.762 | 1.00 | 18 |
| hybrid_rerank | 0.682 | 0.873 | 0.789 | 1.00 | 1,159 |
| graph | **0.697** | **0.879** | **0.800** | 1.00 | 1,193 |

Other metrics so far: extraction board recall 19/20 with exact status; rejected claims by reason {status_outruns_wording 13, self_loop 2, object_type_mismatch 2, denial_without_attribution 1}; entity resolution 16/16 alias pairs merged, 4/4 never-merge traps kept apart. Answer and agent metrics arrive in Chapters 7 and 8.

![Retrieval debug in the app: for each hit, its BM25 rank, dense rank, RRF score, reranker score and graph boost](../img/search-debug.png)

### An honest reading

With 26 questions, differences need error bars. Paired bootstrap on per-question nDCG@10 (10,000 resamples):

| step | Δ nDCG@10 | 95% CI | wins / ties / losses |
|---|---|---|---|
| bm25 → dense | +0.035 | [−0.050, +0.121] | 15 / 0 / 11 |
| bm25 → hybrid | **+0.073** | [+0.017, +0.133] | 20 / 0 / 6 |
| hybrid → hybrid_rerank | +0.028 | [−0.023, +0.080] | 17 / 0 / 9 |
| hybrid_rerank → graph | +0.011 | [+0.002, +0.024] | 10 / 14 / 2 |
| bm25 → graph | **+0.112** | [+0.043, +0.184] | 20 / 0 / 6 |

- **Hybrid is the one clear step.** Dense alone isn't reliably better than BM25 (11 losses). Combining them beats BM25 on 20 of 26 questions. They fail on different questions, which is exactly when fusion works.
- **Reranking mostly fixes the order** (MRR +0.11). Its nDCG gain isn't significant at this size, and it multiplies latency by ~64. It is also worse on four questions (q08, q17, q18, q22: nDCG drops of 0.15–0.24). In q22 ("How did Jensen Huang describe the allegations before he admitted the affair?") it promotes passages about the admission itself. A cross-encoder reads relevance to the words, not to the "before".
- **The graph step is small and safe.** Better or equal on 24 of 26 questions, worse on 2, and nearly all of its gain is on multi-hop questions (0.705 → 0.751: q14 +0.05, q15 +0.12, q17 +0.07). That's what it was built for. On the other types it's a no-op, because a boost that applies to most candidates changes no ranking.
- **λ barely matters.** Over λ ∈ {0, 0.1, 0.2, 0.3, 0.5, 1.0}, nDCG moves within 0.791–0.800. Two hops is never better than one (at λ = 1.0 it costs 0.015): for the Jensen–Shao question the 2-hop neighbourhood covers 52 of 103 entities, so it boosts nearly everything. The real gain is path evidence joining the candidate pool, not the boost.
- **Temporal questions stay hard.** "Before 23 November" is a constraint none of these retrievers can express; q22's failure under reranking is the typical case. Chapter 7's timeline (filtering evidence by date) is the fix, and this is the strongest argument for it.

### Parameter sweeps

**BM25 k1 × b** (nDCG@10; default ★):

| k1 \ b | 0.25 | 0.5 | 0.75 | 1.0 |
|---|---|---|---|---|
| 0.5 | 0.673 | 0.670 | 0.671 | 0.673 |
| 0.9 | 0.680 | 0.683 | 0.686 | 0.681 |
| 1.2 | 0.687 | 0.689 | ★0.689 | 0.682 |
| 1.5 | 0.698 | 0.694 | 0.697 | 0.690 |
| 2.0 | **0.708** | 0.705 | 0.707 | 0.689 |

The surface is nearly flat (0.670–0.708). Higher k1 helps a little: news chunks repeat key names, and a higher k1 lets repetition keep counting before it saturates. b barely matters because chunks have similar lengths by construction. The defaults stay, since +0.02 tuned on the test set isn't worth a non-standard setting.

**Stemming:** nDCG 0.689 → 0.708, MRR 0.809 → 0.795. A wash: stemming merges "investigating/investigation" (better recall) but also conflates words that should stay apart (worse first hit). The unstemmed index stays in hybrid.

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| Vectors in Neo4j's vector index | FAISS / a separate vector DB | One store; graph and vectors one query apart; 288 vectors need nothing more |
| RRF | Weighted score fusion | No parameters; weighted fusion's best α is fragile (0.750–0.776 over α ± 0.2) |
| Rerank the fused top 50 only | Rerank everything | ~23 ms per pair; 50 pairs is the latency ceiling |
| Path evidence enters the rerank pool | Boost only | All of the graph step's gain comes from chunks neither retriever found |
| λ = 0.1, 1 hop | λ = 0.2 (spec start), 2 hops | Best MRR, equal nDCG; 2 hops boosts half the graph |
| Pooled LLM labels with reference answer | Human labels; no reference | No human in the loop; the reference pins down what "answers it" means |
| Capped Recall@10 | Plain recall | Syndication-heavy questions have 20+ relevant chunks |
| Bootstrap CIs in the chapter | Bare means | 26 questions; most differences are noise |

## What went wrong

- **"0 ms".** The first table printed BM25's p50 as 0 ms (integer formatting of 0.11 ms). The cache design mattered here too: scoring and sweeps reuse cached dense results, rerank logits and graph contexts, so the latency pass clears every cache before each query. Otherwise `hybrid_rerank` would look as fast as `hybrid`.
- **2 hops looked like a good idea.** The spec says "1–2 hop neighbourhood". In this graph, Nvidia and Megaspeed are hubs, so 2 hops from almost anything reaches half the entities. A boost given to everything is a boost to nothing.
- **Weighted fusion beat RRF, at one α.** α = 0.5 gave 0.776 vs RRF's 0.762, which is tempting until you look at α = 0.3 and 0.7, both below RRF.
- **The first `expand` query was mangled.** I tried to do the neighbourhood and its claim ids in one Cypher statement with a string-replace hack; the clean version collects the walks (`collect(ys)`) and flattens them in Python.

## Try it

```bash
uv run pin load                                   # now also embeds chunks into the vector index
uv run pin search "Singapore cloud firm investigated" --mode dense
uv run pin search "How is Jensen Huang connected to Sam Shao?" --mode graph --debug
uv run pin eval --no-judge                        # table from existing labels (~3 min with sweeps)
uv run pin eval --no-judge --no-sweeps --configs hybrid graph
uv run pin label                                  # the 10-label spot-check sample
uv run pin label q19                              # all labels for one question
uv run pin label q23 a_de0f572deb26_c002 2        # human override (wins over the model)
uv run python scripts/phase5_report.py eval/results/<file>.json
```

## The running question

*What links the Super Micro indictment to Alice Huang?* (q13) Three entities are linked (Super Micro Computer, Alice Huang, and "indictment" → United States v. Liaw, et al.), and "links" makes it a connection question, so shortest paths run. By config:

| bm25 | dense | hybrid | hybrid_rerank | graph |
|---|---|---|---|---|
| 0.73 | 0.43 | 0.56 | 0.76 | 0.76 |

Dense does worst: the question's words fit a hundred passages about Alice Huang and none about the case. Graph ties rerank here. One path-evidence chunk that neither retriever found made rank 7 (`--debug` shows `bm25_rank=None dense_rank=None`), but it was graded "related", so nDCG doesn't move. The 8 chunks graded "answers it" are case reports (Fortune, Al Jazeera, TweakTown, WJLA and the DOJ release) that name Megaspeed *and* its former executive in one passage. Four of them are in the graph top 10. The DOJ's own release (`a_c2ed59a526e7_c004`) is not: it says "Megaspeed" but never "Alice Huang", and the link to her lives in the graph, not in that passage. Retrieval finds the passages; the hops are the answering step's job. Putting the hops together and keeping "charged" apart from "reported" is the answering step's job, in Chapter 7.

## Interview drill

1. **Why RRF over a weighted sum of scores?** *Scores from BM25 and cosine live on different, query-dependent scales. A weighted sum needs normalisation and a tuned weight, and the best weight here was fragile (±0.03 nDCG for α ± 0.2). RRF uses ranks only, has one constant that rarely matters, and was within 0.014 of the best weighted fusion with nothing to tune.*
2. **Your relevance labels come from an LLM. Why trust them?** *Partially: pooled TREC-style, a fixed rubric, one-line rationales I can audit, a spot-check (10/10 defensible), human overrides that win, and judged@10 reported so unjudged results are visible. Known biases: pool bias, the judge seeing a reference, same-family self-preference, and tuning on the test set. The next step is 50 human labels to estimate judge agreement (Cohen's κ).*
3. **The reranker costs ~64× the latency. Is it worth it?** *For a board where an analyst reads the first hits, MRR matters: +0.11. But its nDCG gain isn't significant on 26 questions, and it hurt 9. I'd keep it for Ask (one query, a human waiting anyway), skip it for type-ahead, and reconsider a smaller reranker or caching per query.*
4. **What does the graph step actually add?** *+0.011 nDCG overall (CI excludes zero), all of it on multi-hop questions. It comes from path evidence entering the candidate pool, not the boost: λ from 0 to 1 moves nDCG by < 0.01, and 2 hops hurts because hubs make the neighbourhood half the graph.*
5. **What breaks first at 100 times the data?** *Labels and latency. Pooled judging grows with questions × retrievers × depth: ~$3 here, hundreds of dollars with 30k chunks and a real question set, so you sample and add human audits. The cross-encoder over 50 candidates becomes the latency floor, so you'd distil it or batch on GPU. Neo4j's vector index (HNSW) is fine at 30k chunks, but 2-hop neighbourhoods on hubs explode, so you cap degree or weight by edge specificity. And BM25 in Python memory should move to Lucene (Neo4j full-text, or OpenSearch).*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Dense retrieval | Search by nearest neighbours in an embedding space | 05 |
| Bi-encoder | Model that embeds query and passage separately, so passages can be precomputed | 05 |
| Cross-encoder | Model that reads query and passage together and scores the pair | 05 |
| Vector index | Index for approximate nearest-neighbour search over embeddings (HNSW in Neo4j) | 05 |
| Query instruction | Prefix an asymmetric embedding model expects on queries only | 05 |
| Reciprocal Rank Fusion (RRF) | Fusion by summing 1/(k + rank) across result lists | 05 |
| Reranking | Re-scoring a short candidate list with a more expensive model | 05 |
| Graph boost | Score bonus for chunks that are evidence in the query's graph neighbourhood | 05 |
| Gold set | Fixed questions with expected answers, used to evaluate | 05 |
| Pooling | Judging only the union of top results from several systems | 05 |
| LLM-as-judge | Using a model to grade relevance or answers, with known biases | 05 |
| MRR | Mean reciprocal rank of the first relevant result | 05 |
| nDCG@10 | Graded ranking quality of the top 10, normalised by the ideal | 05 |
| Paired bootstrap | Resampling questions to get a confidence interval on a difference | 05 |
