# 03 · From text to claims

## Where we are

[Chapter 1](01-corpus.md) produced 288 chunks from 67 original articles and documents. [Chapter 2](02-bm25.md) made them searchable by keyword and ended on a limit: BM25 finds the *neighbourhood* of an answer ("Super Micro", "indictment", "Megaspeed") but can't say who did what to whom, on whose word, or how firmly. This chapter turns prose into structured, sourced claims.

## What this chapter adds

An extraction step that sends every chunk to `claude-sonnet-5-5` once, gets back entities and claims through a tool call, and then *distrusts* the answer: a deterministic verifier checks every claim against the chunk and drops what it can't support. Results are cached on disk, so a rerun costs nothing. Each article also gets a three-sentence summary for the headline rail.

```mermaid
flowchart LR
  C[(chunks.jsonl)] --> K{cache hit?}:::new
  K -- yes --> V
  K -- no --> L[claude-sonnet-5-5<br/>record_extraction tool<br/>cached system prompt]:::new --> D[(data/cache/extract<br/>one JSON per chunk)]:::new --> V[Verifier<br/>quote · entities · types · status]:::new
  V --> E[(extractions.jsonl<br/>567 claims)]:::new
  V --> R[(rejected_claims.jsonl<br/>18 claims + reason)]:::new
  A[(articles + text)] --> S[3-sentence summaries]:::new --> A
  L -.-> U[(llm_usage.jsonl)]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### A claim is not a fact

The unit of this project is the **claim**: *subject, predicate, object*, plus how firmly it is asserted and by whom. "Shao acted for Megaspeed" is worthless to an analyst. "The DOJ, in a superseding indictment, charges that Shao acted for Megaspeed", with the sentence, is evidence. So every claim carries:

| Field | Example from our corpus |
|---|---|
| subject, predicate, object | Shuwei “Sam” Shao · ACTED_FOR · Megaspeed |
| status | `charged` (one of 7, weakest to strongest: reported → alleged_by_officials → charged → confirmed_by_party → admitted → pleaded_guilty → convicted) |
| polarity | `affirms` or `denies`: denials are claims too |
| attributed_to | "US Department of Justice" |
| quote + offsets | "used his companies as a front to conceal that server orders he placed were on behalf of Megaspeed…", characters 1,103–1,223 of the DOJ release |
| qualifier, value, event_date | "former"; "approximately $2.5 billion"; "2026-03" |

The predicate set is closed (14 predicates). An open vocabulary would give "worked for", "acted on behalf of" and "was a front for" as three relations that never meet in the graph.

### Structured output through a tool

The model returns data by *calling a tool* whose JSON Schema is the output format: `record_extraction(entities[], claims[])`. With `strict: true` the API guarantees the arguments validate against the schema, so there is no "parse the JSON out of the prose" step. Strict mode needs every property in `required`, so optional fields became *required but nullable* (`"type": ["string", "null"]`).

The spec asked for forced tool use (`tool_choice: {"type": "tool"}`). On `claude-sonnet-5-5` that returns:

```
400 tool_choice: type "tool" and "any" are not supported for this model.
```

So the call uses `tool_choice: auto` plus rule 1 of the prompt ("Always respond by calling `record_extraction` exactly once"), and the code reminds the model once if it ever answers in text. In 288 calls it never did.

### The prompt: tables, rules, three worked examples

The system prompt (6,892 tokens) holds the predicate table, the status table, 11 rules and three worked examples taken from real chunks: a DOJ press release (charges), a DCD trade piece (officials' conclusions *and* two denials), and the Singapore MHA statement (a party describing its own investigation, so `confirmed_by_party`). Each example ends with *Notes* on what was deliberately **not** extracted. Negative examples teach precision better than more positive ones. The status rules are the heart of it:

- an indictment, or a prosecutor speaking about the case → `charged` (never `convicted`);
- "officials believe / concluded" → `alleged_by_officials`;
- a party about itself → `confirmed_by_party`; a person about themselves → `admitted`;
- an outlet asserting something, even "is alleged to", with no official source → `reported`.

The prompt opens by saying who reads the output and what an error costs ("a missed claim costs little; a wrong status or an invented link misleads an analyst"). That one sentence moves the model toward precision over coverage.

### Prompt caching

Every one of the 288 calls sends the same 6,892-token system prompt and only ~600 tokens of chunk. Marking the system block with `cache_control: {"type": "ephemeral"}` makes the API store that prefix. The first call *writes* it (billed at 1.25×), and later calls *read* it at 0.05× of the input price ($0.10 vs $2 per million tokens on Sonnet 5.5). The runner makes one call alone before starting the 8 parallel workers, so the cache is warm before the burst. Measured:

| | tokens | cost |
|---|---|---|
| Cache write (once) | 6,892 | $0.017 |
| Cache reads | 1,978,004 | $0.198 |
| Uncached input (the chunks) | 177,909 | $0.356 |
| Output | 144,119 | $1.441 |
| **Extraction total, 288 calls** | | **$2.01** |
| Same calls without caching | | $5.77 |

91% of input tokens came from the cache. Output now dominates the bill: claims are verbose JSON with quotes.

### Two caches, two jobs

Prompt caching saves money *within* a run. The **disk cache** makes a *rerun* free: each result is stored as `data/cache/extract/<key>.json`, where the key is a hash of (prompt version, chunk text, outlet, date, headline). The prompt version is itself a hash of the system prompt, the tool schema, the model and the effort setting, so editing the prompt invalidates exactly what it should, and nothing serves stale output silently. Failed calls aren't cached, so a rerun retries them. The verifier runs on the *cached raw output*, so tightening or loosening verification (which happened, see below) costs zero calls.

### Verification: trust, but check

LLM output is a proposal. `yarn/extract/verify.py` accepts a claim only if:

1. **subject and object are listed entities.** No dangling names.
2. **No self-loops.** "Nvidia INVESTIGATED_BY Nvidia" (its board investigating) was proposed twice.
3. **The quote is an exact substring of the chunk**, tolerating only whitespace runs and curly/straight quote marks. The stored quote is then re-cut from the original text with its character offsets, so the UI can highlight it, and the offsets are also mapped onto the full article.
4. **Entity types fit the predicate.** `CHARGED_IN` needs a LegalCase object. "Willy Sun PLEADED_GUILTY_IN Yih-Shyan Liaw" (a person) was rejected.
5. **A denial names its denier.**
6. **The status doesn't outrun the wording.** `charged`, `admitted`, `pleaded_guilty` and `convicted` need cue words ("indict", "charged", "admitted", "pleaded") in the sentence that contains the quote. `charged` is also licensed when the chunk is about a charge *and* the claim is attributed to a prosecutorial source, because DOJ releases restate the indictment sentence by sentence without repeating "alleged". Weak statuses need no licence: under-claiming isn't the failure that matters.

The rejection log keeps the reason and the full proposed claim, so every drop can be audited.

### Real numbers

| | |
|---|---|
| Chunks / with at least one claim | 288 / 195 |
| Entity mentions (distinct surfaces) | 989 (186) |
| Claims proposed → kept → rejected | 585 → 567 → 18 (3.1%) |
| Distinct (subject, predicate, object, polarity) surface keys | 235 |
| Denials | 27 |
| Claims with an amount (`value`) | 49 |

By status: reported 248 · confirmed_by_party 138 · charged 139 · alleged_by_officials 32 · admitted 7 · pleaded_guilty 3 · convicted 0. Zero `convicted` is correct: nobody in this story has been convicted.

By predicate: EXECUTIVE_OF 122 · INVESTIGATED_BY 113 · DIVERTED_TO 88 · CHARGED_IN 43 · CUSTOMER_OF 41 · ALLEGED_INTELLIGENCE_ASSET_OF 35 · BOARD_MEMBER_OF 25 · OPERATES_IN 25 · SUBSIDIARY_OF 22 · ACTED_FOR 16 · PART_OF 15 · SUPPLIED 9 · PERSONAL_RELATIONSHIP_WITH 9 · PLEADED_GUILTY_IN 4.

Rejections by reason (final verifier):

| Reason | Count | Example |
|---|---|---|
| status_outruns_wording:charged | 11 | "In October 2023, English allegedly placed a purchase order…", attributed only to "authorities" |
| status_outruns_wording:admitted | 2 | "Huang gave 'very explicit' details about his romantic relationship…": the sentence reports testimony, it doesn't say he admitted |
| self_loop | 2 | Nvidia INVESTIGATED_BY Nvidia |
| object_type_mismatch | 2 | Sun PLEADED_GUILTY_IN *Yih-Shyan Liaw* |
| denial_without_attribution | 1 | A "denies" polarity on a sentence that denies nothing |

A 20-claim random spot check of the *kept* claims: 17 fully supported, 3 weak. "Jensen Huang EXECUTIVE_OF Nvidia" rests on a quote about "his reinstatement" that doesn't name him. "Megaspeed OPERATES_IN Malaysia" is inferred from a sentence about Alibaba renting chips "through Megaspeed". Kress becoming interim CEO is tagged `confirmed_by_party`, though a tech blog reported it. The verifier checks that a quote *exists* and that its *status* is licensed. It can't check that the quote *entails* the relation. That would need an LLM judge or NLI model, a cost-precision trade I've noted for Phase 5.

### Summaries

The 67 original articles each get a three-sentence summary (`claude-sonnet-5-5`, effort `low`), told to keep attribution ("prosecutors allege") and stay within scope. Cost: 67 calls, $0.37. Al Jazeera's begins: *"The DOJ alleges in an unsealed indictment that Chinese electronics executive Shuwei "Sam" Shao … conspired to evade US export controls…"* The UI shows these summaries instead of the copyrighted text.

![Extraction's output as an analyst sees it: one thread, its strongest status, and every supporting quote with its outlet, date and attribution](../img/edge-evidence-drawer.png)

## How it's built

| File | What it does |
|---|---|
| `yarn/llm.py` | The only place that calls Claude: streaming, 180 s HTTP timeout, a wall-clock watchdog, 3 attempts, and a usage row per call in `data/processed/llm_usage.jsonl` |
| `yarn/extract/schema.py` | Predicates, statuses and the strict `record_extraction` tool |
| `yarn/extract/prompt.py` | System prompt (tables, rules, 3 worked examples) and the per-chunk user message (outlet, date, headline, chunk) |
| `yarn/extract/verify.py` | `locate_quote` (whitespace- and quote-mark-tolerant, offset-preserving), `sentence_window`, `status_licensed`, `verify_claim` |
| `yarn/extract/run.py` | Cache keys, the call with one reminder retry, the parallel runner (warm-up call, then 8 threads), writing extractions and rejections |
| `yarn/extract/summarize.py` | Cached three-sentence summaries written into `articles.jsonl` |
| `scripts/phase3_report.py` | Every number in this chapter |

`locate_quote` normalises both strings while keeping, for each normalised character, its index in the original. A match in normalised space then maps straight back to exact original offsets. That's how the stored quote can be guaranteed to be `chunk[char_start:char_end]`. The DOJ release shows it working: the Shao quote sits in two overlapping chunks, at characters 1,103–1,223 of `…_c000` and 302–422 of `…_c001`, and both map to the same article span, 1,103–1,223. Chapter 4 relies on that to fold the two into one piece of evidence.

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| `strict` tool + `tool_choice: auto` + prompt rule | Forced `tool_choice` (spec); structured outputs | Forced choice returns 400 on this model; strict mode still guarantees the schema |
| Effort `medium` | `low`, `high` | Identical claims on a probe chunk at low and medium (6.3 s vs 7.3 s); medium is the safer default for status judgements |
| Cache key = prompt version + chunk + metadata | Chunk hash only | A prompt edit must invalidate old results |
| Deterministic verifier | LLM judge for every claim | Free, auditable and re-runnable from cache; an entailment judge is a later, measured addition |
| Weak statuses need no licence | Check every status | Over-claiming misleads; under-claiming only costs strength |
| Prosecutorial attribution licenses `charged` in a charge context | Sentence-level cue only | DOJ releases restate the indictment without repeating "alleged"; the narrow rule rejected 26 correct claims |
| Wall-clock watchdog per call | HTTP read timeout only | Keep-alive pings defeat read timeouts (see below) |

## What went wrong

- **The run that never finished, twice.** The first smoke test (3 chunks, non-streaming) sat silent for over five minutes. I switched to streaming, set a 180 s timeout, and the full run stalled again at chunk 28: eight workers idle for 8 minutes while a fresh call from another process answered in 0.7 s, with rate-limit headers showing full headroom. So the API was fine and our process was stuck on open connections. A streaming response that stalls still gets server keep-alive pings, and each ping resets the HTTP *read* timeout, so it never fires. The fix is a `threading.Timer` that closes the stream from outside after a wall-clock deadline, which unblocks the read and lets the call retry. I tested it by forcing a 2 s deadline on a long essay request: `CallTimeout` after 2.7 s. The final run had zero timeouts, but the guard now protects every LLM call in the project. Lesson: an HTTP timeout bounds *silence*, not *duration*.
- **My verifier was too strict, and the logs showed it.** The first full verification rejected 44 of 585 claims, 37 of them for "status outruns wording: charged". Reading all 37 showed that 33 were DOJ releases stating the charged conduct plainly ("Shao financed the procurement of servers … the DOJ said"). That's exactly a prosecutor's statement about a charged case, which my own prompt calls `charged`. The rule looked only at the sentence around the quote. Widening it (charge context + prosecutorial attribution) recovered 26 claims at zero cost, because verification runs on cached output. Lesson: read the rejection log before tuning a prompt. Here the prompt was right and the check was wrong.
- **A sentence window that leaked.** The first version of `sentence_window` extended past a quote that already ended with a full stop, into the next paragraph. That made "Liaw, 71, is awaiting trial." look `charged` because the *next* paragraph said "As alleged". A unit test caught it.

## Try it

```bash
uv run pin extract --limit 3          # 3 chunks; cached after the first time
uv run pin extract                    # all 288 chunks + 67 summaries
uv run pin extract                    # again: calls_made 0
uv run python scripts/phase3_report.py
uv run pytest tests/test_verify.py -q # 6 passed
```

The rerun, verbatim:

```
288 chunks: 288 cached, 0 to call (claude-sonnet-5-5)
              chunks: 288
          calls_made: 0
          from_cache: 288
              failed: {}
            entities: 989
     claims_proposed: 585
         claims_kept: 567
  rejected_by_reason: {'object_type_mismatch': 2, 'denial_without_attribution': 1, 'self_loop': 2, 'status_outruns_wording:charged': 11, 'status_outruns_wording:admitted': 2}
           summaries: {'summarised': 67, 'calls_made': 0}
```

The usage log had 358 rows before that command and 358 after.

**LLM cost of this phase:** 357 calls (288 extraction, 67 summaries, 2 effort probes): 292,335 uncached input tokens, 1,991,788 cache-read tokens, 161,000 output tokens, about **$2.41**.

## The running question

*What links the Super Micro indictment to Alice Huang?* For the first time the corpus can answer in structured claims, each with a quote:

```
Shuwei “Sam” Shao -ACTED_FOR-> Megaspeed          [charged]             US Department of Justice
   "As alleged in the superseding indictment, Shuwei ‘Sam’ Shao worked on behalf of Megaspeed"
Alice Huang -EXECUTIVE_OF-> Megaspeed International Pte Ltd [confirmed_by_party]  Singapore MHA
   "given her position as then-CEO, Chairperson, and one of the key controllers of Megaspeed"
Alice Huang -ALLEGED_INTELLIGENCE_ASSET_OF-> Chinese intelligence [alleged_by_officials]  DCD
   "The New York Times reports that American officials concluded that Alice Huang was a Chinese intelligence asset"
Alice Huang -ALLEGED_INTELLIGENCE_ASSET_OF-> Chinese intelligence [reported, DENIES]  KATU
   "Huang told lawmakers he did not know and still does not believe Alice Huang is a Chinese intelligence asset."
Megaspeed -CUSTOMER_OF-> Supermicro               [confirmed_by_party, DENIES]  Fortune
   "Megaspeed was, in fact, blocked by Supermicro in February 2025 and was never a customer or end user of Supermi…"
```

So the chain is: the indictment charges Shao with acting for **Megaspeed**, and Megaspeed's then-CEO was **Alice Huang** (per Singapore's own statement), whom US officials suspect of being an intelligence asset (denied by Jensen Huang and Beijing). The Super Micro link needs care. Super Micro says Megaspeed was never its customer. The DOJ documents never name Super Micro at all, only "the U.S. Manufacturer". Our extraction faithfully produced `Liaw EXECUTIVE_OF the U.S. Manufacturer`, and only the press identifies that as Super Micro.

What's still wrong: the same fact appears as many separate rows. There are 567 claims but only 235 distinct surface keys, and "Megaspeed", "Megaspeed International", "Megaspeed International Pte. Ltd." and "MegaSpeed" are four different strings. Chapter 4 resolves entities ("the U.S. Manufacturer" will be the hardest), folds claims by key, ranks status across sources, and puts the result in a graph where this chain is one path query.

## Interview drill

1. **Why not let the model write JSON in its reply and parse it?** *A strict tool schema makes the API guarantee valid, typed arguments, so no regex-from-prose, no repair loop. The schema also documents the contract in code.*
2. **How do you know the extraction is right?** *Three layers: deterministic verification on every claim (quote substring, entity membership, type constraints, status licence), a reason-coded rejection log you actually read, and spot checks against a gold set. Here 3.1% were rejected, and a 20-claim spot check found 17 fully supported. The verifier can't check entailment: that's the known gap.*
3. **Explain your two caches.** *Prompt caching reuses a byte-identical prefix within minutes: 91% of input tokens were cache reads, cutting extraction from $5.77 to $2.01. The disk cache is keyed by prompt version + chunk and makes reruns free, so verification can be re-tuned without new calls.*
4. **The LLM says "charged" and the sentence says "the DOJ said". Who's right?** *The prompt's status rules decide, not the model's confidence or my regex. A prosecutor's statement about a charged case is `charged`, so the verifier was widened to accept prosecutorial attribution in a charge context. The opposite direction, a weak source upgraded to a strong status, is what the check must block.*
5. **What breaks first at 100 times the data?** *Cost and wall time scale linearly with chunks: ~$0.007 per chunk and ~3 s each, so 29k chunks is ~$200 and needs the Batches API (50% cheaper, asynchronous) instead of 8 threads. The bigger break is quality monitoring: you can't read 1,800 rejection lines, so you need sampled human review, reason-rate dashboards and a gold set that grows. Duplicates explode too (567 rows for 235 keys here), so resolution and folding must be incremental, not a rebuild.*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Claim | A sourced (subject, predicate, object) assertion with status, polarity, attribution and quote | 03 |
| Status | How firmly a claim is asserted, from `reported` to `convicted` | 03 |
| Polarity | Whether evidence affirms or denies a claim | 03 |
| Tool use | The model returns structured arguments by calling a declared tool | 03 |
| Strict tool | A tool whose input the API guarantees to match its JSON Schema | 03 |
| Prompt caching | Reusing a stored, byte-identical prompt prefix at a fraction of the input price | 03 |
| Disk cache | Results stored by content hash so reruns make no calls | 03 |
| Verification | Deterministic checks that drop unsupported LLM claims | 03 |
| Rejection log | Every dropped claim with its reason, for audit | 03 |
| Worked example | A demonstration input and output in the prompt, including what not to extract | 03 |
| Effort | API setting that trades model thoroughness for tokens and time | 03 |
| Watchdog | A timer that aborts a call that runs past a wall-clock deadline | 03 |
