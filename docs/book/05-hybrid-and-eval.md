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
    G[gold.yaml · 60 questions] --> P[pool top 20 of 6 retrievers]
    P --> J[REASON_MODEL grades 0/1/2<br/>2,829 labels]
    J --> M["Recall@10 · MRR · nDCG@10 · p50"]
  end
  class eval new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

**A note on the numbers.** This chapter was first written on the first corpus (82 articles, 288 chunks) with 30 gold questions. Since then the corpus has grown to 164 headlines (738 chunks) and the gold set to 60 questions. Every number below is from the rerun of 22 December 2026 on the larger corpus, unless it says "first corpus". Some conclusions changed, and where they did, both are shown. That is the most useful thing in the chapter: a result that held on 26 questions and did not hold on 52.

### Why one retriever isn't enough

BM25 matches words. Ask *"What did Singapore's government say about probing the executive's alleged spy ties?"* (q11), and the passages that answer it say "Ministry of Home Affairs", "investigations" and "Alice Huang", none of which are in the question. BM25 scores nDCG@10 = 0.34 on it. A **dense** retriever embeds question and passage into the same 384-dimensional space, where "the executive's alleged spy ties" lands near passages about her and Chinese intelligence. It scores 0.74. The reverse also happens: dense scores 0.16 on *"Operation Gatekeeper Nvidia GPUs seized"* (q04), because an operation name is just a rare token, which is exactly what BM25 is good at (0.62).

By question type (nDCG@10, 52 answerable questions):

| | exact_entity | paraphrase | multi_hop | temporal | conflict |
|---|---|---|---|---|---|
| bm25 | **0.880** | 0.520 | **0.536** | 0.512 | 0.612 |
| dense | 0.716 | **0.591** | 0.522 | **0.628** | **0.722** |

Neither dominates, which is the whole case for hybrid search.

### Dense retrieval in Neo4j

Each of the 738 chunks (212 words on average, max 333, so everything fits bge-small's 512-token window) is embedded once with `BAAI/bge-small-en-v1.5`. The vectors are cached on disk by text hash and written to `Chunk.embedding`, where the `chunk_embedding` **vector index** (cosine, 384 dimensions) serves `db.index.vector.queryNodes`. Keeping vectors in Neo4j means a single store holds text, vectors and graph. The query and the YARN neighbourhood are one round-trip apart.

**The query instruction.** bge v1.5 was trained with queries prefixed by *"Represent this sentence for searching relevant passages: "* and passages left bare. Measured on the gold set: with the instruction nDCG@10 0.630 / MRR 0.667, without it 0.603 / 0.616. That's a 5-point MRR gain for one string (11 points on the first corpus). Asymmetric retrieval models need the asymmetry.

### Fusion: why ranks, not scores

For q01 the top three BM25 scores are 10.50, 8.67, 8.57; the top three cosine scores are 0.873, 0.860, 0.854. Adding them is meaningless: BM25's scale (unbounded, depends on query length and IDF) swamps cosine's (a narrow band near 0.85). **Reciprocal Rank Fusion** throws scores away and uses only ranks:

```latex
\mathrm{RRF}(d) = \sum_{\text{lists}} \frac{1}{60 + \mathrm{rank}(d)}
```

A chunk ranked 1st by one retriever and absent from the other gets 1/61 = 0.0164. A chunk ranked 2nd and 1st gets 1/62 + 1/61 = 0.0325. Agreement wins, and k = 60 keeps one list's top hit from dominating. What happens with scores instead:

| Fusion | nDCG@10 | First corpus |
|---|---|---|
| raw scores, 0.5 / 0.5 | 0.647 (BM25 decides everything) | 0.710 |
| min-max normalised, α = 0.3 / 0.5 / 0.7 | 0.672 / 0.696 / 0.670 | 0.750 / 0.776 / 0.743 |
| **RRF, no parameters** | **0.702** | 0.762 |

On the first corpus, normalised weighted fusion edged out RRF at one α (0.776 against 0.762). That α was picked on the test questions themselves, and 0.2 either way lost more than it gained. On the larger corpus the edge is gone: RRF beats every weighted setting. That's what "needs calibration" means in practice. RRF is the default because it has nothing to tune, and so nothing to go stale when the corpus changes.

### Reranking: reading the pair together

Bi-encoders (dense) embed question and passage *separately*, so they can be precomputed. A **cross-encoder** (`bge-reranker-base`) reads `[question, passage]` as one input and outputs a relevance logit. That's far more accurate in principle, but nothing can be precomputed. So we run it only on the fused top 50. It costs ~1.3 s per query on an M-series GPU (MPS), against 21 ms for hybrid without it (~60×).

On the first corpus it looked worth it: MRR went 0.764 → 0.873, the first good answer moving up the list. On the larger corpus and the full gold set it adds nothing: MRR 0.729 → 0.736, nDCG@10 0.702 → 0.699. The results section looks at why.

### The graph-aware step

The query's entities are linked (longest n-gram first, exact then fuzzy over every canonical name and alias: *"Sam Shao"* → Shuwei Shao, *"Huang Le"* → Alice Huang, *"Wally Liaw"* → Yih-Shyan Liaw). We take their 1-hop YARN neighbourhood, and each chunk's score becomes

```latex
\mathrm{final} = \sigma(\mathrm{rerank}) + \lambda \cdot \mathrm{boost},\qquad
\mathrm{boost} = \begin{cases}1 & \text{evidence for a claim in the subgraph}\\ 0.5 & \text{mentions a subgraph entity}\\ 0 & \text{otherwise}\end{cases}
```

For *connection* questions ("How is Jensen Huang connected to Sam Shao?"), the §7.6 shortest-path query runs too. Up to 3 evidence chunks per hop (strongest status first) join the rerank pool, even if neither retriever found them.

### Measuring: a gold set, pooled labels, and a model as judge

**Gold set.** 60 questions in six types (§12.1): 12 exact-name, 12 paraphrase, 12 multi-hop, 8 temporal, 8 conflicting-sources and 8 unanswerable. The first 30 come from the spec and were written before the system existed. The other 30 were added on the larger corpus, with the same proportions, about people and events the first set doesn't touch (Tim Teter, Kang Wei, Aivres and Inspur, Swiftdata and the Entity List, Alibaba, how the Singapore inquiry ended). Each reference answer was checked against the sources. Every one of the 52 answerable questions has at least one chunk graded "answers it". The thinnest are q04 (Operation Gatekeeper) and q42 (the New York attorney general), with 1 such chunk each. The broadest is q24 with 38. The 8 unanswerable questions wait for Chapter 7, where abstention is what gets measured.

**Pooling.** Nobody can grade 738 chunks × 52 questions. Instead, the top 20 from each of six retrievers (bm25, bm25_stem, dense, hybrid, hybrid_rerank, graph) are pooled, and only those question-chunk pairs are judged: 2,829 in all. Everything outside the pool is assumed irrelevant. This is how TREC has worked since the 1990s.

**The judge.** A model grades each pooled chunk 0 (irrelevant), 1 (related) or 2 (answers it), in batches of 15, with a one-line rationale and the question's reference answer as a hint. 2,829 labels: 715 × 2, 1,386 × 1, 728 × 0. The first 1,085 (the original questions on the first corpus) were graded by `claude-opus-5-5`: 88 calls, **$3.45**. The other 1,744 (new chunks for the original questions, and everything for the added ones) were graded by `claude-sonnet-5-5`: 144 calls, **$2.52**. 24 of the labels are for chunks of two articles that a later ingest dropped. They are ignored.

**The biases this introduces:**

1. **Pool bias.** A retriever that finds good chunks *outside* the pool gets no credit. Here `judged@10` is 1.00 for every config, so no top-10 contains an unjudged chunk. But a future retriever (Phase 10) would need its own pooling pass, and a few of the sweep settings below sit at 0.99.
2. **Judge bias.** The judge is an LLM grading passages that other models retrieved. It may favour fluent, on-topic passages and over-reward partial answers. It also saw the reference answer, so a passage that answers correctly with facts the reference omits may be under-graded.
3. **Self-preference.** The same model family will later *answer* from these passages (Chapter 7), so its idea of "answers it" and its answering behaviour are correlated.
4. **Tuning on the test set.** λ and every other default were chosen on the first 26 answerable questions. There was no held-out split. The 26 added questions are the nearest thing to one, and the results below show what that is worth: the tuned stack scores 0.750 on the questions it was tuned on and 0.674 on the others.
5. **Two judges.** Opus graded the first 1,085 labels and Sonnet the rest. If one is stricter, the two question sets are graded on slightly different scales. Agreement between them was not measured.
6. **The added questions were written after the system existed**, by someone who had seen what it retrieves. They were aimed at parts of the story the first set missed, which probably makes them harder, not easier, but they are not the same kind of test as the first 30.

**Spot-check** (`pin label` prints a fixed random sample of 10; done on the first 1,085 labels): all 10 grades looked defensible on reading. The one that looked wrong was q19 / `a_2a0a5f0c82cb_c005`, graded 2 for a chunk whose opening is about the Commerce entity list. Further down it says *"the board responded then that it did not intend to reinstate him"*, so the judge was right and my skim was wrong. The most arguable is q23: "billions of dollars' worth" was graded 1 (no specific figure), and a human might call that an answer to "how much".

### Metrics

- **Recall@10**: grade-2 chunks found in the top 10, out of min(#grade-2, 10). Capped, because q24 has 38 relevant chunks and no top 10 can hold them all.
- **MRR**: 1 / rank of the first grade-2 chunk. "How far does a reader scroll?"
- **nDCG@10**: graded gain 2^g − 1 (so "answers it" counts 3 × "related"), discounted by log2(rank + 1), normalised by the best possible ordering of the judged chunks.
- **p50**: median wall-clock latency over the 52 questions with all caches cleared (models already loaded).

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

`pin search "…" --mode graph --debug` shows the pipeline per hit. For the running question:

```
debug: {"linked": {"e_a7c98465e4a2": "super micro", "e_89423fa1a0c6": "alice huang", "e_fa44edeb25bf": "indictment", ...}, "subgraph_entities": 36}
  path: Alice Huang -EXECUTIVE_OF-> Megaspeed International (confirmed_by_party) | Shuwei Shao -ACTED_FOR-> Megaspeed International (charged) | Shuwei Shao -CHARGED_IN-> United States v. Liaw, et al. (charged)
 1.   1.051  a_3e786ee96bd1_c000  TweakTown, 2026-12-09
      bm25_rank=28  dense_rank=8  rrf=0.02607  rerank=2.97  boost=1.0
 8.   0.685  a_c97f47e953c5_c004  Fortune, 2026-05-13
      bm25_rank=None  dense_rank=None  rrf=None  rerank=0.343  boost=1.0
```

Hit 8 has `bm25_rank=None dense_rank=None`: neither retriever found it. It entered through a path hop.

## The results

Run with `uv run pin eval` (λ = 0.1, 1 hop; 52 answerable questions; `eval/results/2026-12-22T185202.json`):

| config | Recall@10 | MRR | nDCG@10 | judged@10 | p50 ms |
|---|---|---|---|---|---|
| bm25 | 0.512 | 0.723 | 0.620 | 1.00 | 0.2 |
| dense | 0.500 | 0.667 | 0.630 | 1.00 | 21 |
| hybrid | 0.591 | 0.729 | 0.702 | 1.00 | 21 |
| hybrid_rerank | 0.605 | 0.736 | 0.699 | 1.00 | 1,271 |
| graph | **0.623** | **0.746** | **0.712** | 1.00 | 1,385 |

The same run, split by question set, next to the first corpus (nDCG@10):

| config | Original 26, first corpus | Original 26, larger corpus | Added 26, larger corpus |
|---|---|---|---|
| bm25 | 0.689 | 0.624 | 0.615 |
| dense | 0.723 | 0.665 | 0.594 |
| hybrid | 0.762 | 0.732 | 0.671 |
| hybrid_rerank | 0.789 | 0.735 | 0.663 |
| graph | 0.800 | 0.750 | 0.674 |

Two things happen from left to right. First, **a larger corpus is a harder test**: the same 26 questions lose 0.03 to 0.07 with 2.5 times as many chunks to rank, because every question now has more near-misses. Second, **new questions are harder than the ones the system was tuned on**: another 0.06 to 0.08 for every method except BM25, which has nothing tuned in it and barely moves. And the last two steps of the stack shrink each time. Reranking plus graph was worth +0.038 on the first corpus, +0.018 on the same questions later, and +0.003 on the added questions.

Other metrics on the larger corpus: extraction board recall 18/20 with exact status (19/20 on the first corpus); rejected claims by reason {status_outruns_wording 23, object_type_mismatch 6, denial_without_attribution 3, self_loop 3, quote_not_substring 3}; entity resolution 18/18 alias pairs merged, 4/4 never-merge traps kept apart. Answer and agent metrics are in Chapters 7 and 8.

![Retrieval debug in the app: for each hit, its BM25 rank, dense rank, RRF score, reranker score and graph boost](../img/search-debug.png)

### An honest reading

Differences need error bars. Paired bootstrap on per-question nDCG@10 (10,000 resamples, 52 questions):

| step | Δ nDCG@10 | 95% CI | wins / ties / losses | first corpus (26 questions) |
|---|---|---|---|---|
| bm25 → dense | +0.010 | [−0.054, +0.071] | 29 / 1 / 22 | +0.035 [−0.050, +0.121] |
| bm25 → hybrid | **+0.082** | [+0.037, +0.127] | 36 / 0 / 16 | +0.073 [+0.017, +0.133] |
| hybrid → hybrid_rerank | −0.003 | [−0.047, +0.041] | 26 / 1 / 25 | +0.028 [−0.023, +0.080] |
| hybrid_rerank → graph | +0.013 | [+0.001, +0.027] | 16 / 29 / 7 | +0.011 [+0.002, +0.024] |
| bm25 → graph | **+0.092** | [+0.044, +0.140] | 37 / 1 / 14 | +0.112 [+0.043, +0.184] |

- **Hybrid is the one clear step, and it got clearer.** Dense alone isn't reliably better than BM25 (22 losses). Combining them beats BM25 on 36 of 52 questions, and the interval is tighter than on 26 questions. They fail on different questions, which is exactly when fusion works.
- **The reranker is a coin flip.** 26 wins, 25 losses, mean −0.003. On the first corpus its gain (+0.028) already wasn't significant, and the chapter said so, but it did move the first good answer up (MRR +0.11). That effect survives only on the original questions (MRR 0.767 → 0.813). On the added ones the reranker makes the first good answer later (0.690 → 0.659). Its big wins and big losses cancel: it lifts q41 (the Malaysian data centre) from 0.47 to 0.94, and drops q38 (Alibaba) from 0.47 to 0.12 and q45 (who owns Megaspeed) from 0.80 to 0.45. For 60 times the latency, that is not a step that earns its keep on this corpus.
- **The graph step is still small and still positive**, with an interval that just excludes zero: better or equal on 45 of 52 questions. But where the gain comes from has changed. On the first corpus nearly all of it was on multi-hop questions (0.705 → 0.751), which is what the step was built for. Now multi-hop is flat (0.553 → 0.553) and on the added multi-hop questions the step costs a little (0.48 → 0.47). The gain is on temporal (0.672 → 0.703) and paraphrase (0.588 → 0.609) questions, where a boost for passages about the named entities breaks ties the reranker got wrong: q40 +0.20, q15 +0.15, q22 +0.14.
- **Multi-hop is where the full stack loses to plain hybrid.** Hybrid scores 0.619 on multi-hop questions, the reranker 0.553 and graph 0.553. The reranker scores each passage against the whole question, and a multi-hop question is answered by two passages that each match half of it. The graph was meant to repair that and no longer does.
- **λ now matters, in the opposite direction.** On the first corpus λ ∈ {0 … 1.0} moved nDCG within 0.791–0.800, and the chapter concluded that the real gain was path evidence joining the candidate pool, not the boost. On the larger corpus λ = 0 (path evidence only) scores 0.697, below the reranker alone, and nDCG rises steadily with λ to 0.723 at λ = 1.0. So the boost is doing the work and the path evidence is not. The likely reason is the graph itself: with 191 entities and 191 threads, the path query for the running question returns 13 paths, several of them through hubs like China, and their evidence chunks crowd the pool. The default stays at λ = 0.1: 0.723 against 0.712 is inside the noise, and choosing it on these questions would repeat the mistake in bias 4.
- **Two hops is still never better than one** (0.701 against 0.712 at λ = 0.1, and worse at every λ). Hubs make the 2-hop neighbourhood most of the graph, and a boost given to everything is a boost to nothing.
- **Temporal questions stay hard** for the retrievers alone (0.51 for BM25, 0.63 for dense). "Before 23 November" is a constraint none of them can express. Chapter 7's date handling is the fix.

### Parameter sweeps

**BM25 k1 × b** (nDCG@10; default ★):

| k1 \ b | 0.25 | 0.5 | 0.75 | 1.0 |
|---|---|---|---|---|
| 0.5 | 0.613 | 0.606 | 0.609 | 0.604 |
| 0.9 | 0.615 | 0.616 | 0.616 | 0.620 |
| 1.2 | 0.620 | 0.621 | ★0.620 | 0.614 |
| 1.5 | 0.631 | 0.626 | 0.621 | 0.618 |
| 2.0 | **0.641** | 0.637 | 0.630 | 0.624 |

The surface is nearly flat (0.604–0.641), as it was on the first corpus (0.670–0.708), and has the same shape. Higher k1 helps a little: news chunks repeat key names, and a higher k1 lets repetition keep counting before it saturates. b barely matters because chunks have similar lengths by construction. The defaults stay, since +0.02 tuned on the test set isn't worth a non-standard setting.

**Stemming:** nDCG 0.620 → 0.661, MRR 0.723 → 0.748. On the first corpus this was a wash (nDCG up 0.02, MRR down 0.01), and the chapter kept the unstemmed index. On the larger corpus stemming helps on both measures. With more articles there are more ways of writing the same thing ("investigating", "investigation", "investigated"), and merging them now finds more than it confuses. Hybrid still uses the unstemmed index. Whether stemming helps *inside* hybrid, where dense already covers word variants, hasn't been tested, and it's the cheapest experiment left open by this chapter.

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| Vectors in Neo4j's vector index | FAISS / a separate vector DB | One store; graph and vectors one query apart; 738 vectors need nothing more |
| RRF | Weighted score fusion | No parameters; weighted fusion's best α was fragile on the first corpus and lost to RRF on the larger one |
| Rerank the fused top 50 only | Rerank everything | ~23 ms per pair; 50 pairs is the latency ceiling |
| Path evidence enters the rerank pool | Boost only | True on the first corpus. On the larger one the boost carries the gain and path evidence doesn't (see above) |
| λ = 0.1, 1 hop | λ = 0.2 (spec start), 2 hops | Chosen on the first 26 questions; 2 hops boosts half the graph. A higher λ now scores slightly better, within noise |
| Pooled LLM labels with reference answer | Human labels; no reference | No human in the loop; the reference pins down what "answers it" means |
| Capped Recall@10 | Plain recall | Syndication-heavy questions have 20+ relevant chunks |
| Bootstrap CIs in the chapter | Bare means | Even with 52 questions, only two of the four steps are distinguishable from zero |

## What went wrong

- **"0 ms".** The first table printed BM25's p50 as 0 ms (integer formatting of 0.11 ms). The cache design mattered here too: scoring and sweeps reuse cached dense results, rerank logits and graph contexts, so the latency pass clears every cache before each query. Otherwise `hybrid_rerank` would look as fast as `hybrid`.
- **2 hops looked like a good idea.** The spec says "1–2 hop neighbourhood". In this graph, Nvidia and Megaspeed are hubs, so 2 hops from almost anything reaches half the entities. A boost given to everything is a boost to nothing.
- **Weighted fusion beat RRF, at one α.** On the first corpus α = 0.5 gave 0.776 vs RRF's 0.762, which is tempting until you look at α = 0.3 and 0.7, both below RRF. On the larger corpus no α beats RRF.
- **Three conclusions didn't survive a larger test.** The first version of this chapter said the reranker fixes the order, the graph step's gain is on multi-hop questions, and λ barely matters. Each was a fair reading of 26 questions, each came with a caveat about sample size, and each is wrong on 52. The caveats were right and the conclusions weren't.
- **Stale chunks crashed the rerun.** `pin load` never deletes: nine chunks from two articles dropped by a later ingest were still in Neo4j, and the vector index returned one that no longer exists on disk. Dense search now asks for 20 extra hits and drops any chunk that isn't in the current corpus.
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

*What links the Super Micro indictment to Alice Huang?* (q13) The query's names are linked (Super Micro Computer, Alice Huang, and "indictment" → United States v. Liaw, et al.), and "links" makes it a connection question, so shortest paths run. By config:

| bm25 | dense | hybrid | hybrid_rerank | graph |
|---|---|---|---|---|
| 0.54 | 0.42 | 0.49 | 0.58 | 0.59 |

Dense does worst: the question's words fit a hundred passages about Alice Huang and none about the case. Graph is a hair ahead of rerank. One path-evidence chunk that neither retriever found made rank 8 (the debug output above), but it was graded "related", so nDCG barely moves. 12 chunks are graded "answers it": case reports that name Megaspeed *and* its former executive in one passage. Four of them are in the graph top 10. Every config scores lower here than on the first corpus (graph was 0.76), though the question and the method are the same. There are now more passages about the indictment and about Alice Huang, and fewer of the top ten are about both.

Retrieval finds the passages. Putting the hops together and keeping "charged" apart from "reported" is the answering step's job, in Chapter 7.

## Interview drill

1. **Why RRF over a weighted sum of scores?** *Scores from BM25 and cosine live on different, query-dependent scales. A weighted sum needs normalisation and a tuned weight. On the first corpus the best weight beat RRF by 0.014 and was fragile. On a corpus 2.5 times the size the same weights all lost to RRF (0.696 at best against 0.702). RRF uses ranks only and has one constant that rarely matters, so there was nothing to re-tune.*
2. **Your relevance labels come from an LLM. Why trust them?** *Partially: pooled TREC-style, a fixed rubric, one-line rationales I can audit, a spot-check (10/10 defensible), human overrides that win, and judged@10 reported so unjudged results are visible. Known biases: pool bias, the judge seeing a reference, same-family self-preference, two different judge models across the label set, and tuning on the test set. The next step is 50 human labels to estimate judge agreement (Cohen's κ).*
3. **The reranker costs ~60× the latency. Is it worth it?** *On this corpus, no. On 26 questions it raised MRR by 0.11 and I kept it. On 52 questions and a larger corpus it wins 26, loses 25, and changes nDCG by −0.003. It hurts most on multi-hop questions, where no single passage matches the whole question. I'd drop it from the default, or try a stronger reranker, and I would not have known without doubling the test.*
4. **What does the graph step actually add?** *+0.013 nDCG overall (CI just excludes zero). On the first corpus the gain was on multi-hop questions and came from path evidence. On the larger one it comes from the boost, on temporal and paraphrase questions, and path evidence adds nothing because the bigger graph returns many more paths. A small effect whose mechanism changes with the data is one to hold loosely.*
5. **You tuned on your test set. How much did that flatter the result?** *About 0.08 nDCG. The tuned stack scores 0.750 on the 26 questions it was tuned on and 0.674 on 26 written later, same corpus, same day. Part of that is the new questions being harder for every method (hybrid drops 0.06 too), and part is that the last two steps add +0.018 on the old questions and +0.003 on the new.*
6. **What breaks first at 100 times the data?** *Labels and latency. Pooled judging grows with questions × retrievers × depth: ~$6 here, hundreds of dollars with 30k chunks and a real question set, so you sample and add human audits. The cross-encoder over 50 candidates becomes the latency floor, so you'd distil it or batch on GPU. Neo4j's vector index (HNSW) is fine at 30k chunks, but neighbourhoods and path queries on hubs explode, which this chapter already saw going from 103 to 191 entities, so you cap degree or weight by edge specificity. And BM25 in Python memory should move to Lucene (Neo4j full-text, or OpenSearch).*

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
