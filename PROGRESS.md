# Progress

Spec: PROJECT_YARN.md (§15 lists the phases). Resume from the first unchecked phase.

## Phases

- [x] Phase 0: Scaffold, Neo4j, `pin` CLI skeleton, pytest and ruff (`00-overview.md`)
- [x] Phase 1: Building a corpus (`01-corpus.md`)
- [x] Phase 2: Keyword search from scratch (`02-bm25.md`)
- [x] Phase 3: From text to claims (`03-extraction.md`)
- [x] Phase 4: Who is who, and the claim graph (`04-graph.md`)
- [x] Phase 5: Hybrid retrieval, and measuring it (`05-hybrid-and-eval.md`)
- [x] Phase 6: The pinboard (`06-pinboard.md`)
- [x] Phase 7: Asking the graph (`07-asking-the-graph.md`)
- [x] Phase 8: The investigator (`08-investigator.md`)
- [x] Phase 9: Shipping it (`09-shipping.md`)
- [x] Phase 10: Communities and global questions, stretch (`10-graphrag-stretch.md`)
- [x] Retrospective (`99-retrospective.md`)

## Status

2026-12-18: Retrospective done (`99-retrospective.md`): numbers for the whole build ($15.96, 974 LLM calls), what I'd do differently, production hardening, the §14 graph ideas (graph-aware RAG, GraphRAG, Graph Language Models, node2vec/TransE/GNNs as leads not evidence), mapping to the job description.
2026-12-18: Phase 10 done. Leiden communities on YARN edges (11 communities, modularity 0.539; the three story threads are c0 Megaspeed, c1 Super Micro, c2 Alice Huang; seed stability NMI 0.954), 7 cited community summaries, global Ask (map-reduce + verifier) in API and UI with the board coloured by community. "What are the main threads in this story?" gets a cited answer covering all three threads plus the other US cases (25 claims, coverage 0.94, 1 unsupported sentence pruned); local Ask missed the Super Micro case. Cost $0.34.
2026-12-18: Phase 9 done. Public-domain demo corpus (5 justice.gov releases, `YARN_DATA=demo`), Dockerfile (CPU torch) + compose app service, CI workflow with an eval gate (demo nDCG@10 per config within 0.03 of eval/baseline.json; tested failing and passing). Clean-clone test: `docker compose up --build` from the shippable files serves the board and graph search. Workflow not run on GitHub (no remote); every step was run locally.
2026-12-18: Phase 8 done. Investigator agent (plain tool-use loop, 6 read-only tools with a guarded Cypher reader, control tools for plan/hypothesis/draft, disconfirmation enforced in code, separate sentence verifier with one revision), `POST /investigate` SSE, UI trace with board pulses. Agent eval: 3/5 tasks succeed, mean checklist coverage 0.84, status 5/5, in budget 5/5, about 5 tool calls and 58 s per task, $1.03 for all five. Forcing ≥8 tool calls lowered coverage to 0.80 at +60% cost.
2026-12-18: Phase 7 done. Ask mode (`POST /ask`, UI chips, path pulse), publication vs event date cutoffs, answer eval: citation precision 0.880 (range 0.87–0.92), coverage 0.65, abstention 4/4, status 29/30, 22/4/0 correct/partial/incorrect. REASON_MODEL switched to Sonnet 5.5 at the user's request. PMO transcript date fixed (graph 110 → 109 threads).
2026-12-17: Phase 6 done. FastAPI (§10 at / and /api) with time-sliced `derive(as_of)`; React/Vite/TS/Cytoscape pinboard (rail, board, drawer, timeline, retrieval debug, light/dark). 7 API tests; Playwright smoke test passes (the Dec 8 DOJ headline lights Shao, Liaw, Chang, the case, Megaspeed).
2026-12-17: Phase 5 done. Dense (bge-small in Neo4j's vector index), RRF, cross-encoder rerank, graph boost with path evidence. 1,085 pooled labels from claude-opus-5-5 (88 calls, ≈$3.43). nDCG@10: bm25 0.689, dense 0.723, hybrid 0.762, hybrid_rerank 0.789, graph 0.800 (bootstrap CIs in Chapter 5). λ=0.1, 1 hop.
2026-12-17: Phase 4 done. 989 mentions resolved to 103 entities (alias, fuzzy, 39 LLM calls, $0.12); 155 claims, 490 evidence edges, 23 denials, 110 YARN edges in Neo4j. Expected board 19/20 = 95% with exact status; Alice ≠ Jensen, Shao ≠ Yang, SDNY not merged into DOJ; §7.6 query returns paths.
2026-12-17: Phase 3 done. 288 chunks extracted with claude-sonnet-5-5 (strict tool, cached system prompt): 585 claims proposed, 567 kept, 18 rejected (reasons logged). Every stored quote is an exact substring (test). Rerun: 0 LLM calls. 67 article summaries. Cost about $2.41 (357 calls).
2026-12-17: Phase 2 done. Own BM25 (plain and stemmed) matches bm25s (lucene) top-10 on 10/10 queries; Neo4j full-text loaded (82 articles, 288 chunks) and compared.
2026-12-17: Phase 1 done. 79 articles with text (67 originals, 12 syndicated copies), 3 paywalled metadata records, 288 chunks. Syndication groups A, B and C each fold into one. All chunk offsets verified.

## Next

All phases done. Book PDF for the Boox Note Air (docs/book/yarn-book.pdf), emailed to the user. Book rewritten on 2026-12-22 from the evaluations on the larger corpus (not re-sent).

## Open gaps

- **Unreachable sources (HTTP 403, respected):** cybernews.com, cotton.senate.gov (letter PDF and press release), commerce.gov joint statement PDF (ingested from justice.gov instead), hpcwire.com, axios.com, gvwire.com (2), spglobal.com, cfodive.com, business-standard.com, upi.com.
- **Bot challenges (not bypassed):** justice.gov/usao-sdny (March 2026 charges) and justice.gov/usao-cdca (ALX Solutions). The justice.gov/opa versions of both releases are ingested.
- **VentureBeat** reinstatement article: HTTP 429 after retries. **The Register**: robots.txt disallows. **PC Gamer**: TLS self-signed certificate in chain on this network.
- **MHA 2026-10-31 clarification**: one URL 404s; the 2026-10-30 clarification and the 2026-11-12 statement are ingested.
- **Not found:** SDNY superseding indictment PDF (the caption "United States v. Liaw, et al." comes from the DOJ release), congressional transcript of Huang's December testimony (reported as not published), DOJ joint-statement-era Nvidia newsroom page (SEC 8-K exhibit used instead).
- **GDELT:** only 6 of 471 discovered URLs passed the allowlist; the DOC API covers a rolling ~3-month window only.
- **Extraction entailment:** the verifier checks quote existence and status licence, not that the quote entails the relation; a 20-claim spot check found 3 weak claims. Candidate fix: an entailment judge; deferred (Phase 5 spent its judging budget on relevance labels).
- **SDNY PART_OF DOJ:** no source sentence states it, so the expected edge is missing (19/20). Not added by hand (§4 rule).
- **Extraction misreadings on the board:** e.g. Super Micro INVESTIGATED_BY SPF ("sought information relating to Supermicro"), Super Micro CUSTOMER_OF Nvidia labelled confirmed_by_party. 60 of 110 YARN edges are single-source.
- **Gold-set tuning:** λ, hops and the fusion comparison were tuned on the same 26 questions they're reported on; no held-out split. Judge-human agreement not yet measured (10-label spot check only).
- **Month-only dates:** DCD ("Megaspeed exec with close ties…") and Tom's Hardware ("Former Chinese gaming company…") have month-only seed dates and no date in their text, so they sit on the 1st of the month. DCD on 1 Oct 2026 makes the intelligence allegation look 4 weeks older than the NYT report.
- **Answer citation coverage 0.65:** summary sentences often go uncited although the prompt requires it. Candidate fix: a repair pass that asks for citations on the uncited sentences.
- **"charged" on non-defendants:** extraction licenses `charged` for any relation a charging document alleges (Megaspeed DIVERTED_TO China). The answer context spells it out, but a separate status or predicate would be cleaner.
- **Agent briefs can drop a link the hypothesis named:** the verifier checks what the brief says, not what it should say (running question: Alice Huang EXECUTIVE_OF Megaspeed went missing in revision). Candidate fix: check that every edge on the hypothesis path is in the brief or explicitly dropped.
- **Agent checklist misses are reading misses** (t3 passport and interview date, t4 period and unit per figure). More tool calls didn't help (measured).
- **CI not yet run on GitHub:** the repository has no remote. The workflow's steps pass locally (lint, tests 50 passed / 19 skipped in a clean copy, demo load, eval gate).
- **Global Ask sees only the graph:** threads that never became entity-to-entity claims (the congressional hearings) are invisible to it. Candidate fix: route by question type, or merge local and global answers.
