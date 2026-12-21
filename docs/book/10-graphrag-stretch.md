# 10 · Communities and global questions

## Where we are

Ask (Chapter 7) and Investigate (Chapter 8) both start from what a question *names*. "What links the Super Micro indictment to Alice Huang?" names two entities. Linking finds them, retrieval pulls passages and claims around them, and the answer follows the path between them.

Now ask "What are the main threads in this story?" It names nothing. Retrieval returns whatever passages sound most like "main threads", and the answer can only summarise those ten passages. We ran it through local Ask: it described Megaspeed, Alice Huang and the congressional hearings, then listed under *missing*:

> The Super Micro case is not covered.

The largest criminal case in the corpus, with 48 claims, was left out because no retrieved passage happened to be about it.

This chapter adds the GraphRAG idea in miniature.

- Split the graph into **communities** of densely connected entities (Leiden).
- Summarise each community once, with citations.
- Answer story-wide questions by **map-reduce over the summaries**: every community gets a say, not just the ten passages a retriever found.

![Global mode: the main threads, cited; the board coloured by community](../img/global-threads.png)

## What this chapter adds

```mermaid
flowchart LR
  Y[109 YARN edges] --> W[entity graph<br/>74 nodes, 97 weighted pairs]:::new
  W --> L[Leiden, seed 42<br/>modularity 0.54]:::new
  L --> C[11 communities<br/>6 of size ≥ 3 + 1 pooled]:::new
  C --> S[7 cited summaries<br/>pin communities]:::new
  Q[global question] --> M[map: each community<br/>relevance 0–100 + points]:::new
  S --> M
  M --> R[reduce: cited answer<br/>from relevant points]:::new
  R --> V[verifier<br/>Chapter 8]
  V --> UI[Global mode:<br/>answer + board by community]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### Communities: where the threads are dense

A **community** is a set of nodes with many edges among themselves and few to the rest. The standard score for a split is **modularity**: the fraction of edge weight inside communities, minus what you'd expect if edges were placed at random while keeping each node's degree. Zero means no better than chance. Real social and citation networks usually land between 0.3 and 0.7.

Our graph is the YARN edges collapsed to entity pairs: 74 entities and 97 pairs. The weight is `1 + log2(1 + sources)` summed over a pair's threads, so a thread with five sources pulls harder than a single report:

```python
for y in yarn:
    a, b = sorted((ix[y["subject"]], ix[y["object"]]))
    weight[(a, b)] += 1 + math.log2(1 + y["n_sources"])
g = ig.Graph(n=len(ids), edges=list(weight), edge_attrs={"weight": list(weight.values())})
p = la.find_partition(g, la.ModularityVertexPartition, weights="weight", seed=42)
```

**Leiden** (Traag et al., 2019) improves on the older Louvain method. Both move nodes between communities greedily to raise modularity, then merge each community into one node and repeat. Leiden adds a refinement step that guarantees every community is internally connected. Louvain can produce communities that are two pieces with nothing between them.

On our graph, at seed 42:

| Community | Entities | Claims | Most central entities |
|---|---|---|---|
| c0 Megaspeed probe | 24 | 36 | Megaspeed, Speedmatrix, Malaysia, Commerce, BIS, Aivres, Tan Yong Pong |
| c1 Super Micro case | 15 | 48 | China, Liaw, Super Micro, United States v. Liaw, Sun, "the U.S. Manufacturer", Chang |
| c2 Alice Huang | 14 | 21 | Alice Huang, Nvidia, Jensen Huang, Singapore Police Force, Chinese intelligence services, MSS |
| c3 ALX Solutions case | 5 | 4 | ALX Solutions, Chuan Geng, Shiwei Yang, FBI |
| c4 Fanyue Gong complaint | 3 | 2 | Fanyue Gong, Hong Kong |
| c5 Operation Gatekeeper | 3 | 2 | Alan Hao Hsu, Hao Global LLC |
| c6 smaller threads (pooled) | 10 | 5 | five 2-entity communities |

Nothing told the algorithm about "three threads". The partition finds them from the edges alone:

- the **diversion investigation** around Megaspeed (c0);
- the **criminal case** around Super Micro (c1);
- the **intelligence allegations** around Alice Huang (c2).

Each separate DOJ case breaks off on its own. The overall modularity is 0.54.

The edges *between* communities are the interesting ones. `communities.json` records them:

| From | Crossing threads |
|---|---|
| c0 Megaspeed → c2 Alice Huang | 6 |
| c0 Megaspeed → c1 Super Micro | 3 |
| c1 Super Micro → c2 Alice Huang | 3 |

The running question lives on exactly these bridges.

### Resolution and stability

Plain modularity has a known **resolution limit**: it can't see communities smaller than a scale set by the graph's total size. The RB-configuration variant adds a resolution parameter γ. Higher γ gives more and smaller communities:

| γ | Communities | Largest five | Modularity |
|---|---|---|---|
| 0.5 | 8 | 26, 23, 14, 3, 2 | 0.531 |
| 1.0 (= plain modularity) | 11 | 24, 15, 14, 5, 3 | 0.539 |
| 1.5 | 13 | 19, 13, 10, 7, 6 | 0.536 |
| 2.0 | 15 | 13, 10, 9, 7, 6 | 0.482 |

At γ = 0.5, the Super Micro case absorbs the separate DOJ cases (ALX Solutions, Fanyue Gong, the Florida case) into one 23-entity "US prosecutions" community. At γ = 2.0, Megaspeed and Singapore's inquiries (13 entities) split off from the Malaysian side, and the Super Micro case shrinks to a seven-entity core: the three defendants, Broker-1, the case, Super Micro and the SEC. γ = 1 gives the story's own three-way split, with the separate cases apart, and the highest modularity, so we keep it.

Leiden is randomised, so the seed matters. Over ten seeds, the partitions agree with seed 42 at a normalised mutual information (NMI) of **0.954 on average, 0.872 at worst**. The count varies between 10 and 12 communities. What changes from seed to seed is the small fry: whether a 2-entity case sits on its own or joins a neighbour. The three big communities stay. The seed is fixed for reproducibility, and `stability` is stored with the result.

### Summaries written once, cited

`pin communities` writes one summary per community with 3 or more entities, plus one pooled summary for all the 2-entity ones: 7 calls in total. The input is the community's own claim lines, the same format as Chapter 7's [K] blocks. The output must cite claim ids sentence by sentence:

> **Super Micro server diversion to China case.** Prosecutors charge Yih-Shyan Liaw, Ruei-Tsang Chang and Ting-Wei Sun in United States v. Liaw, et al., and Shuwei Shao was later charged in the same case [cl_6acc61c0fc9c][cl_668b01ea0862][cl_7dfdb1b7cc02][cl_d579dbac2b64]. … Alleged values conflict: about or nearly $2.5 billion in some lines, over $2.5 billion in others, and at least $510 million in others [cl_1ef7cab76d4a]… Sun pleaded guilty, according to the DOJ [cl_98ceaec8395f].

Summaries are cached by content hash. They're computed offline, so a global question never waits for them.

### Global search is map-reduce

GraphRAG's "global search" (Edge et al., 2024) answers from summaries in two steps.

**Map.** Each community gets the question, its summary and its claim lines. It returns a relevance score from 0 to 100 and up to five points, each point with claim ids. Any id the community doesn't own is dropped in code, so a community can't cite another's claims:

```python
valid = set(c["claim_ids"])
points = [
    {"point": p["point"], "claim_ids": [i for i in p["claim_ids"] if i in valid]}
    for p in out["points"]
    if any(i in valid for i in p["claim_ids"])
]
```

**Reduce.** Points from communities scoring at least 20 go, highest first, into one call that writes the answer, citing claim ids.

Then the **Chapter 8 verifier** checks each sentence against the claims it cites, and unsupported sentences are cut.

For "What are the main threads in this story?", the map scores were:

| Community | Relevance |
|---|---|
| c0 Megaspeed probe | 85 |
| c1 Super Micro case | 85 |
| c2 Alice Huang | 72 |
| c3 ALX Solutions | 45 |
| c4 Fanyue Gong | 45 |
| c5 Operation Gatekeeper | 35 |
| c6 smaller threads | 25 |

The answer leads with the three threads and closes with the other US cases. It cites 25 claims, covers 94% of its sentences, and makes 9 model calls in all. The answer is under "The running question" below.

### Local vs. global, on the same question

| | Local Ask (Ch. 7) | Global Ask |
|---|---|---|
| Covers Megaspeed / Super Micro / Alice Huang | ✓ / ✗ / ✓ | ✓ / ✓ / ✓ |
| Mentions the other US cases | vaguely ("separate U.S. cases") | by name, with status |
| Mentions the congressional hearings | ✓ (Meeks, Warren, Ricketts) | ✗ |
| Cites | passages and claims | claims only |
| Model calls | 1 | 7 map + 1 reduce + 1 verify |

Each wins something. Global sees every community, but only what became a YARN edge. The hearings live in passages (quotes from senators), not in claims between entities, so no community contains them. Local reads passages, so it found the hearings, but only the ten passages retrieval chose. A production system would route: global for "what are the main…" or "summarise…" questions, local when the question names entities. Or it would run both and merge.

## How it's built

| File | What |
|---|---|
| `yarn/graph/communities.py` | `entity_graph`, `detect` (Leiden, optional resolution), `stability` (NMI over seeds), `build` (summaries, cross-links, JSON), `colour_map` |
| `yarn/answer/global_ask.py` | `map_community`, `run_global`: map in parallel, reduce, verify, prune |
| `yarn/cli.py` | `pin communities` |
| `yarn/api/app.py` | `POST /ask {question, scope: "global"}`, `GET /communities`; graph nodes carry `community` |
| `web/src/Drawer.tsx` | `GlobalView`: answer with claim chips, verifier line, relevance bar per community |
| `web/src/cyStyle.ts`, `Board.tsx` | `node.comm[community="cN"]`: a coloured halo per community while a global answer is open |
| `tests/test_communities.py` | Two triangles and a bridge split into two (deterministic), colour map, map-step id filtering |
| `pyproject.toml` | `python-igraph`, `leidenalg` (§6: "Phase 10 only") |

## Design decisions

- **Communities on entity pairs, not on claims.** Several YARN threads between the same two entities (Shao `ACTED_FOR` and `CHARGED_IN`…) add weight to one edge. Leiden's input should be "how strongly are these two connected", not a multigraph.
- **Weight by sources, not by status.** A charged claim and a reported one are equally *connected*. Status is about truth, not topology. Sources measure how much the story talks about a link.
- **Pool tiny communities.** Five 2-entity communities each get a summary of one sentence. Pooling them costs one call instead of five and gives the map step one "everything else" voice.
- **Claim ids only.** Summaries and global answers cite claims, never passages. A claim id maps to a thread on the board and to its quotes in the evidence drawer.
- **Verify, then prune conservatively.** The same verifier as Chapter 8. When it drops a sentence, the uncited lead-in sentences that relied on its citations go with it (below).
- **Offline summaries, online map-reduce.** Summaries depend only on the graph, so they're computed by `pin communities` after `pin load`. The map step depends on the question, so it runs per question, cached by hash.

## What went wrong

- **A map step mixed up two claims.** For the main-threads question, the Megaspeed community cited `cl_11a104db1a3a` (Security Boulevard on Inspur procurement) for "Reuters reports an $804M Speedmatrix purchase". That fact is real, but it's `cl_c23e4dd29bb1`. The verifier caught it ("the cited item mentions Inspur procurement but no $804M"), and the sentence was cut. The map step's id check only confirms an id *belongs to the community*, not that it supports the point.
- **Pruning left orphans.** "US officials allege she was an intelligence asset. China disputes this. No formal US investigation is confirmed [cl_…]." The verifier dropped the third sentence, which was wrong. The first two had borrowed its citations (Chapter 8's grouping rule), so after pruning they stood uncited. Fix: `_prune` now removes the borrowers along with the sentence they borrowed from, with a test.
- **The fix costs recall.** In the governments answer, "Singapore's MHA, Customs and PM confirmed inquiries." was true. The model put its citations on the *next* sentence ("Officials allege diversion to Malaysia [ids]"), which was unsupported. Both went. We prefer losing a true sentence to keeping an uncited one. The verifier's verdicts on this answer: support rate 0.79, 2 sentences dropped, coverage 0.83.
- **The congressional thread isn't a community.** Warren and Meeks quoting Huang lives in passages, not in entity-to-entity claims, so global Ask can't see it (above). That's a limit of summarising the *graph*, not the corpus.

## Try it

```bash
uv run pin communities          # 7 summary calls the first time, then free; writes data/processed/communities.json
uv run python -c "from yarn.answer.global_ask import run_global as g; print(g('What are the main threads in this story?')['answer_markdown'])"
curl -s -X POST localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Which governments are investigating this story?", "scope": "global"}' | jq .communities
uv run pytest tests/test_communities.py
```

In the UI, choose **Global** and ask a story-wide question. Each card gets a coloured halo for its community: blue for Megaspeed, red for Super Micro, purple for Alice Huang. The drawer shows how much each community contributed. Close the drawer and the halos go.

![The map step: relevance per community](../img/global-communities-drawer.png)

Cost of the chapter: 28 calls, **$0.34**. That's 7 summaries, 14 map calls for two questions, 2 reduce calls, 4 verify calls and 1 local Ask for comparison. A new global question costs about $0.10.

## The running question

*What links the Super Micro indictment to Alice Huang?* The communities give the clearest structural answer yet. The indictment sits in **c1** and Alice Huang in **c2**. They're different communities because most of what's said about each is internal to it.

Between them run 3 direct threads, and 6 more threads run from Alice Huang's community to **c0**, the Megaspeed investigation, which itself has 3 threads into the case. The link goes *through Megaspeed*. That's what Chapter 7's path search and Chapter 8's agent found, but here it falls out of the topology alone, before any question is asked.

The global answer to "What are the main threads?", after verification:

> The story centers on alleged diversion of advanced US chips and servers to China, pursued by several governments and in multiple US cases, with most points still allegations or reports.
>
> - **Megaspeed probe:** US Commerce, DOJ and BIS investigations are confirmed by the parties, and Singapore and Malaysia have confirmed their own probes [cl_0b0616ec5614][cl_2c7c344da6f7][cl_d680569d18a3]. Singapore's MHA alleges diversion to Malaysia, while diversion to Chinese entities is only reported [cl_1d86ff4c6533][cl_ac27e2b2d57b]. Aivres, an Inspur subsidiary, reportedly supplied Megaspeed, and federal investigators allege Megaspeed supplied Alibaba [cl_c6801ad0a6aa][cl_9c295b72264b].
> - **Super Micro case:** Liaw, Chang and Sun are charged in United States v. Liaw (SDNY), and Shuwei Shao was later charged [cl_6acc61c0fc9c][cl_d579dbac2b64]. A charging document alleges executives of the "U.S. Manufacturer" diverted servers to China, and reports identify it as Super Micro [cl_ca7e51e9a277][cl_491d587d981d]. The alleged value conflicts: about $2.5 billion versus at least $510 million [cl_1ef7cab76d4a][cl_4172d382beb9]. Sun pleaded guilty per DOJ, and Supermicro confirmed an SEC investigation [cl_98ceaec8395f][cl_3228f595368b].
> - **Alice Huang:** US intelligence officials allege she was a Chinese intelligence asset, and China disputes this [cl_efb3d3310851][cl_13920564cfc9]. Singapore police are investigating her [cl_57af197077f0]. Jensen Huang admitted a personal relationship with her [cl_cbbe694f322c].
> - **Other US cases:** Chuan Geng and Shiwei Yang are charged under the Export Control Reform Act, and the FBI is investigating ALX Solutions [cl_ec69daa40b1d][cl_14f1a468c6da]. Fanyue Gong is charged in a criminal complaint alleging diversion to Hong Kong [cl_dbb160ce0078][cl_fb79b07e6f8f]. Alan Hao Hsu and Hao Global LLC pleaded guilty in Operation Gatekeeper, per DOJ [cl_6104cb4b3019][cl_8aa2ad01fc2a].

## Interview drill

1. **When does GraphRAG's global search beat plain RAG?** *When the answer is spread across the whole corpus and the question names nothing to retrieve on: "main threads", "what themes", "summarise". Retrieval returns the k most similar passages and misses entire topics. Here local Ask dropped the Super Micro case. Map-reduce over community summaries gives every region of the graph a say. It loses whatever never became a graph edge: the congressional quotes.*
2. **What is modularity, and what's its weakness?** *Edge weight inside communities minus what you'd expect at random with the same degrees. Higher is better, 0.54 here. Its weakness is the resolution limit: it can't find communities below a size set by the whole graph. A resolution parameter (RB-configuration γ) fixes that. Pick γ by modularity and by whether the communities make sense. γ = 1 gives the story's three threads; 0.5 folds every DOJ case into one prosecutions cluster, 2.0 splits the Megaspeed investigation by country.*
3. **Leiden vs. Louvain?** *Same greedy move-and-aggregate idea. Leiden adds a refinement phase that guarantees connected communities and converges to better partitions. It's randomised, so fix the seed and report stability across seeds: NMI 0.95 mean, 0.87 worst over 10 seeds here.*
4. **How do you keep community summaries honest?** *Write them from claim lines that carry status, sources and disputes, and require a claim id per sentence. Restrict each map step to its own community's ids, which code enforces. Verify the final answer sentence by sentence and cut what fails. We still caught a wrong-but-owned id. Ownership isn't support, so the verifier is the real check.*
5. **What breaks first at 100 times the data?** *The map step. With 700 communities, one call each per question is $10 and a minute. GraphRAG's answer is a hierarchy: Leiden run recursively gives levels, so you map over the 10 top-level summaries first and descend only into relevant ones. Second, summaries go stale: each new article changes some communities. Recompute only those whose claim set changed (hash per community), and keep ids stable by matching new communities to old ones by overlap.*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Community | A set of nodes with dense edges inside and sparse edges outside | 10 |
| Modularity | Within-community edge weight minus its expected value under random rewiring | 10 |
| Leiden | Community detection by greedy moves, refinement and aggregation; communities are guaranteed connected | 10 |
| Resolution parameter (γ) | Knob in RB-configuration modularity: higher γ, smaller communities | 10 |
| NMI | Normalised mutual information: agreement between two partitions, 0 to 1 | 10 |
| Community summary | A cited, LLM-written description of one community, computed offline | 10 |
| Global search (map-reduce) | Answering from every community summary: map scores each, reduce writes the answer | 10 |
