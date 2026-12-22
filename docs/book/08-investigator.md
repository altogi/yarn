# 08 · The investigator

## Where we are

[Chapter 7](07-asking-the-graph.md) answers one question from one context window. It retrieves once, prompts once and answers. Real investigative work doesn't look like that. "Build a who's-who of everyone charged in the SDNY case" needs a look at the case card, then a search for the defendants, then a check on who pleaded. Each step depends on what the last one found.

This chapter adds **Investigate**: an agent that plans, calls tools, forms a hypothesis, looks for evidence against it, drafts a brief, and has that brief checked sentence by sentence by a separate verifier. Every step streams to the UI, and the cards and threads each tool touches pulse on the board.

![Investigate: the trace (plan, tool calls, hypothesis, verification) and the brief](../img/investigate-trace.png)

## What this chapter adds

```mermaid
flowchart TD
  T[task] --> P[record_plan]:::new
  P --> G{gather}:::new
  G -->|search| S[hybrid retrieval<br/>Chapter 5]
  G -->|graph_neighbors / graph_path| N[(Neo4j)]
  G -->|cypher_read| CY[guarded read-only Cypher]:::new
  G -->|get_claim / get_article| ST[store]
  S & N & CY & ST --> G
  G --> H[record_hypothesis]:::new
  H --> DIS[≥1 disconfirming call<br/>enforced in code]:::new
  DIS --> D[submit_draft]:::new
  D --> V[verifier call:<br/>each sentence vs its cited text]:::new
  V -->|unsupported| R[one revision]:::new
  R --> V
  V -->|passed / pruned| B[brief + evidence table<br/>+ open questions]:::new
  P & G & H & D & V & B -.SSE events.-> UI[drawer trace<br/>board pulses]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### An agent is a loop, not a framework

Strip away the vocabulary and an agent is a `while` loop around one API call. The model gets a system prompt, some tool definitions and the conversation so far. It answers with text, tool calls, or both. You run the tool calls, append the results as `tool_result` blocks, and call again. The loop stops when the model stops calling tools, or when you stop it. The whole of `yarn/agent/loop.py` is that loop plus the bookkeeping around it:

```python
while True:
    if run.tools >= b.max_tools or run.tokens >= b.max_tokens or time.time() - t0 > b.max_seconds:
        ...  # budget exhausted: ask for a draft with what it has
    msg = _call(run, system, messages, tools)
    messages.append({"role": "assistant", "content": msg.content})  # keep thinking blocks intact
    uses = [c for c in msg.content if c.type == "tool_use"]
    if not uses:
        ...  # nudge once ("call submit_draft"), else stop
    results = []
    for u in uses:
        if u.name in TOOLS:                       # a data tool: run it, stream the summary
            run.tools += 1
            yield {"type": "tool_call", "n": run.tools, "name": u.name, "input": u.input}
            out = TOOLS[u.name](**u.input)
            yield {"type": "tool_result", ...}
        elif u.name == "submit_draft":            # a control tool: checked, then verified
            ...
        results.append({"type": "tool_result", "tool_use_id": u.id, "content": _truncate(out)})
    messages.append({"role": "user", "content": results})
```

There are two kinds of tool. **Data tools** read the world. **Control tools** (`record_plan`, `record_hypothesis`, `submit_draft`) read nothing. They exist so the model's reasoning steps arrive as typed, schema-checked events the loop can see, stream and enforce. A plan written as free text is a paragraph. A plan sent through `record_plan` is `{"task": …, "sub_questions": […]}`, and the UI can render it as a list.

### Six read-only data tools

| Tool | What it does | Typical result |
|---|---|---|
| `search(query, mode)` | Chapter 5 retrieval: BM25, dense, hybrid or graph | 10 passages with chunk ids, outlet and date |
| `graph_neighbors(entity, hops, min_status)` | Claims around an entity, filtered by status | "Alice Huang: 12 claims" |
| `graph_path(a, b, max_hops)` | Shortest YARN paths between two entities | Alice → Megaspeed → Shao, each with its status |
| `cypher_read(query)` | Free read-only Cypher, guarded | Rows, capped at 50 |
| `get_claim(claim_id)` | Every quote behind one claim, plus disputes | The supporting and disputing quotes |
| `get_article(article_id)` | Metadata, summary and an excerpt | Never the full text (§5 copyright) |

Each tool takes names as well as ids. `"Sam Shao"` resolves through the alias index from Chapter 4. Every result carries `_entity_ids` and `_claim_ids`, which the loop strips from what the model sees and sends to the UI, so the board can pulse what each call touched.

### Guardrails for free-form Cypher

Letting a model write database queries is the riskiest thing in this chapter, so `cypher_read` has three independent layers:

```python
WRITE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|FOREACH)\b"
    r"|\bCALL\s+(?!db\.index\.(?:fulltext|vector)\.query)",  # only index queries may CALL
    re.I,
)


def cypher_read(query: str) -> dict:
    if not is_read_only(query):
        return {"error": "rejected: read queries only (no CREATE/MERGE/DELETE/SET/REMOVE/DROP/CALL)"}
    q = with_limit(query)  # append a LIMIT 50, or lower a higher one

    @unit_of_work(timeout=CYPHER_TIMEOUT_S)  # 5 s per transaction
    def work(tx):
        return tx.run(q).data()

    with driver().session(default_access_mode="READ") as s:
        rows = s.execute_read(work)  # a read transaction: the server refuses writes too
```

The regex can be fooled; the read transaction can't. A query that slipped past the regex would still fail on the server. The tests check the regex on text alone, and no write query is ever sent to the database, not even as a test.

### Steps the code enforces, steps the prompt suggests

The system prompt describes a method: plan, gather, hypothesise, disconfirm, draft. In the first test run the model gathered, then drafted. It skipped the hypothesis and never searched for denials. That's typical: a prompt sets a strong prior, not a guarantee.

So the steps that matter for trust are enforced in code. `submit_draft` returns an error unless a hypothesis was recorded **and** at least one data tool was called after it:

```python
elif u.name == "submit_draft":
    exhausted = run.tools >= b.max_tools or over
    if hypothesis_at is None and not exhausted:
        out = {"error": "not yet: call record_hypothesis first, then look for denials or contrary evidence."}
    elif hypothesis_at is not None and run.tools <= hypothesis_at and not exhausted:
        out = {"error": "not yet: after the hypothesis, make at least one disconfirming tool call ..."}
```

The model reads the error as a tool result and complies. In every run since, the trace shows a hypothesis followed by a call like `search("Liaw denies not guilty")` or `search("Alice Huang denies Megaspeed")`. The rule is cheap: one extra tool call, about 2 s. And it's the step a human investigator most often skips.

### A verifier that isn't the author

When the model submits a draft, the loop doesn't take its word for it. A separate call, with its own system prompt and no access to the agent's reasoning, receives:

- every sentence of the draft, numbered, with the ids that sentence cites;
- the text behind each cited id: the claim line and its quotes for a claim id, the chunk text for a chunk id.

For each sentence it returns `supported`, `partial`, `unsupported` or `n/a` (framing). The loop also flags sentences that cite an id the agent never retrieved. Unsupported sentences go back to the agent, inside the `tool_result` of `submit_draft`, for **one** revision. Anything still unsupported after that is cut from the brief, and the brief is marked "N unsupported sentences removed".

Two text details mattered more than expected:

```python
CITES_AFTER_STOP = re.compile(r"([.!?])\s*((?:\[(?:a_[0-9a-f]{12}_c\d{3}|cl_[0-9a-f]{12})\])+)")


def normalise_cites(md):  # "fact. [id] Next" -> "fact [id]. Next"
    return CITES_AFTER_STOP.sub(r" \2\1", md)
```

Writers often put the citation after the full stop. A naive splitter then attaches `[id]` to the *next* sentence and fails the right one. And a bullet like **"Ruei-Tsang 'Steven' Chang, 53, Taiwan citizen.** He was a sales manager [id]." has a lead-in with no citation of its own. `cited_sentences` lets a lead-in borrow the next cited sentence's ids within the same line. Without that, the verifier was cutting true sentences: in one run Chang's name vanished from the who's-who.

![Mid-run: each tool result pulses the cards and threads it touched, and the highlight grows into the region the agent has explored](../img/investigate-running.png)

### Knobs, and what each one trades

| Knob | Default | More of it buys | And costs |
|---|---|---|---|
| `max_tools` | 12 | **Exploration**: more sub-questions checked | Latency, tokens, more chances to wander |
| `min_tools` | 0 | Forced exploration before a draft | Tokens. It *lowered* coverage here (below) |
| `max_revisions` | 1 | **Accuracy**: unsupported sentences get a second chance | One verifier call and one agent call, about 15 s |
| Disconfirmation rule | on | Denials surface; fewer one-sided briefs | One tool call |
| Verifier | separate call | **Control**: the brief is checked by something that didn't write it | About 2 s and 10–25k tokens per draft |
| `max_seconds` / `max_tokens` | 180 / 400k | Long runs can finish | A runaway run costs more before it's stopped |

Three axes run through this table.

- **Exploration vs. exploitation.** Every extra call might find the missing fact, or might fill the context with near-duplicates.
- **Accuracy vs. latency.** Verification and revision roughly double the time after the draft.
- **Autonomy vs. control.** The more the model decides alone (which tools, when to stop), the more the code has to check at the boundaries: the plan exists, a hypothesis was tested, every sentence is supported, the budget holds.

### The agent eval

`eval/agent_tasks.yaml` holds five tasks from §13. Each has a checklist of what a good brief must contain, written before any run. For example, t2 (the who's-who) checks: the four defendants, their roles, Sun's guilty plea, Chang and Shao as fugitives, and "allegations; presumed innocent".

A judge call grades each item `yes / partial / no` and checks status language. A task **succeeds** when:

- checklist coverage is at least 0.8 (partial counts ½);
- status language is kept;
- at most one sentence was cut;
- the run stayed in budget.

Latest run (`eval/results/agent_2026-12-21T195257.json`, Sonnet 5.5, default budget, on the corpus of 164 headlines):

| Task | Success | Coverage | Tool calls | Model calls | Tokens | Seconds | Verifier |
|---|---|---|---|---|---|---|---|
| t1 routes by which chips reached China | ✗ | 0.50 | 6 | 7 | 80k | 51 | 1 revision |
| t2 SDNY who's-who | ✓ | 0.80 | 5 | 8 | 113k | 65 | 1 revision |
| t3 the Singapore investigations | ✗ | 0.50 | 5 | 6 | 72k | 38 | passed first time |
| t4 the dollar figures, by source | ✗ | 0.60 | 7 | 9 | 128k | 66 | 1 revision, then a sentence cut |
| t5 the intelligence allegation, for and against | ✓ | 0.90 | 6 | 10 | 113k | 61 | 1 revision |
| **Total** | **2/5** | **0.66** | 29 | 40 | 508k | 56 avg | status 4/5, in budget 5/5 |

Cost: 45 calls (including the judge), **$1.20** for all five tasks, or about $0.24 per brief.

The same five tasks on the first corpus of 82 articles (`agent_2026-12-18T082833.json`) scored better:

| | First corpus (82 articles) | Latest (164 headlines) |
|---|---|---|
| Success | 3/5 | 2/5 |
| Mean coverage | 0.84 | **0.66** |
| Per task (t1 to t5) | 0.92, 1.00, 0.67, 0.70, 0.90 | 0.50, 0.80, 0.50, 0.60, 0.90 |
| Status language kept | 5/5 | 4/5 |
| Passed the verifier first time | 3/5 | 1/5 |
| Tool calls, tokens | 25, 450k | 29, 508k |
| Cost | $1.03 | $1.20 |

**More sources made the agent worse.** The corpus more than doubled. The agent made four more tool calls and read 13% more tokens, so each call showed it a smaller share of what there was. Coverage fell on four of five tasks.

- **t1** is the largest drop (0.92 → 0.50) and the only status failure. The brief covers Speedmatrix and the Indonesia and Malaysia routes, but not Shao's charges or the Super Micro scheme, and it says the Super Micro link to Megaspeed isn't established. It also rates a general claim "charged" while saying Megaspeed's status as a defendant is unknown. On the first corpus the same task found all of this.
- **t3** misses the same specifics as before, and more: no 24 June 2025 police interview, no impounded passport, and it doesn't separate the espionage question from the false-declaration probe. Those facts sit in a few Singapore ministry passages that the agent didn't retrieve.
- **t4** has every dollar figure. It still doesn't say *which period and which unit* each figure covers, and it now misses the basis for Bloomberg's number (136,000 units, from customs data). That needs reading the passages closely, not more calls.
- **t2 and t5** pass. t2 lost a little: it doesn't say plainly that Shao acted for Megaspeed, or that the defendants are presumed innocent.

This is the answer eval's finding ([Chapter 7](07-asking-the-graph.md)) at a larger scale. There, four answers were wrong because the right passage wasn't among the ten the model saw. Here a brief is built from five to seven tool results, each one a slice of what matched, and on the larger corpus the slice is thinner. The checklists were written for the first corpus and weren't changed, so the comparison is fair. Five tasks is a small sample, and a single run of an agent isn't deterministic, so treat 2/5 against 3/5 as a direction, not a measurement. The drop in mean coverage across four tasks is the stronger signal.

### More exploration made it worse

The obvious fix for missed details is to force more gathering. This was tested during the build, on the first corpus, and has not been rerun on the larger one. With `min_tools=8` (eval `agent_2026-12-18T083540.json`):

| | Default (min 0) | min_tools = 8 |
|---|---|---|
| Success | 3/5 | 3/5 (t3 fixed, t1 broke) |
| Mean coverage | **0.84** | 0.80 |
| Tool calls | 25 | 42 |
| Tokens | 450k | 675k |
| Cost | $1.03 | $1.64 |
| Mean seconds | 58 | 73 |

t3 found the ministry passage on its seventh call. But t1, with 30% more context, dropped the Indonesia route and Sun's plea, which it had covered before. More context is not more attention. Past a point, near-duplicate passages crowd out the specific ones, and the draft becomes a summary of the most repeated facts. The larger corpus has since made the same point in a different way: more passages about the same events, and lower coverage. The default stays at 0: the agent decides when it has enough, and the disconfirmation rule ensures it has checked at least once. What the agent needs is tools that rank and deduplicate better, not a larger budget.

## How it's built

| File | What |
|---|---|
| `yarn/agent/tools.py` | 6 data tools, `resolve_entity`, the Cypher guard (`is_read_only`, `with_limit`), JSON schemas |
| `yarn/agent/loop.py` | System prompt, 3 control tools, `Budget`, `investigate()` generator, `verify()`, `cited_sentences()`, `_prune()` |
| `yarn/api/app.py` | `POST /investigate`: a `StreamingResponse` of server-sent events, `event: <type>\ndata: <json>` |
| `web/src/api.ts` | `stream()`: reads SSE from a POST with `fetch` and a `ReadableStream` (EventSource only does GET) |
| `web/src/Drawer.tsx` | `InvestigateView`: trace, brief with citation chips (src → reader, claim → thread), evidence table, open questions |
| `web/src/App.tsx` | Each `tool_result` pulses its entities and threads and grows the highlight; `final` lights the cited threads |
| `yarn/evaluation/agent.py` | Runs the 5 tasks two at a time, judges each checklist, writes `eval/results/agent_*.json` with cost |
| `tests/test_agent.py` | Guard (9 cases, text only), `with_limit`, citation grouping, pruning, entity resolution, SSE framing with a fake agent |

The event stream from one run, abridged:

```text
event: plan        {"sub_questions": ["Who is charged?", "What are their roles?", "What statuses?", "Any denials?"]}
event: tool_call   {"n": 1, "name": "graph_neighbors", "input": {"entity": "United States v. Liaw", "hops": 2}}
event: tool_result {"n": 1, "summary": "United States v. Liaw, et al.: 37 claims", "entity_ids": [...], "ms": 22}
event: tool_call   {"n": 2, "name": "search", "input": {"query": "Liaw Super Micro indictment charged defendants"}}
event: tool_result {"n": 2, "summary": "10 passages: Fortune 2026-05-13; KATU 2026-03-20; ...", "ms": 2165}
event: hypothesis  {"hypothesis": "Four charged: Liaw (pleaded not guilty), Chang (fugitive), Sun (pleaded guilty), Shao (fugitive)"}
event: tool_call   {"n": 4, "name": "search", "input": {"query": "Liaw denies not guilty Chang Shao arrested"}}
event: draft       {"confidence": "medium", ...}
event: verify      {"passed": true, "support_rate": 0.95, "dropped": []}
event: final       {"tool_calls": 4, "llm_calls": 6, "tokens": 65956, "seconds": 63.9, ...}
```

![The brief: citation chips open the reader (src) or the thread's evidence (claim)](../img/investigate-brief-drawer.png)

## Design decisions

- **A plain loop, not a framework** (§2). The loop is 470 lines you can read top to bottom. Every message the model sees is built in one function.
- **Control tools, not output parsing.** Plans, hypotheses and drafts arrive as strict JSON. Free text from the model is shown as `thought` events but never parsed.
- **Raw ids as citations.** Chapter 7 numbered its context blocks `[C3]`. The agent sees results from many calls, so numbers would collide. Chunk and claim ids are stable and map straight to the reader and the board.
- **Revision feedback goes in the tool result.** The verifier's verdicts return as the `tool_result` of `submit_draft`, not as a new user message. That keeps the conversation valid (every `tool_use` gets exactly one result), and the model reads it as feedback on its own action.
- **Results truncated at 7,000 characters.** A 2-hop neighbourhood of Megaspeed is 44 claims. Truncation keeps one tool call from taking over the context. The summary still reports the full count.
- **Sonnet 5.5 for agent, verifier and judge** (the user asked for a lighter model). One investigation costs about $0.20. A first test with Opus took roughly twice as long per call.
- **Two tasks in parallel in the eval.** Four tripped rate limits; one at a time took 6 minutes.

## What went wrong

- **The agent resolved "United States v. Liaw" to the person Liaw.** N-gram linking matched the longest name inside the string, and the case's name *is* a person's name plus a prefix. The first who's-who never saw the case card, so it missed Sun's guilty plea, which is recorded there. Fix: exact alias first, then a *prefix* of a canonical name, then n-gram linking.
- **The method in the prompt was skipped.** No hypothesis, no denial search, in the first run. Fix: enforce in code (above).
- **The verifier cut true sentences.** "**Chang, 53, Taiwan citizen.** He was a manager [id]." lost its lead-in as uncited. And citations after the full stop were attached to the wrong sentence. Fix: `normalise_cites` and `cited_sentences`, with tests.
- **Forcing exploration lowered quality** (above). Measured, kept as a finding, default unchanged.
- **The running question lost its key link.** See below. The brief numbers its chain 1, 2, 3, 5, 6. Link 4 (Alice Huang as a former Megaspeed executive) disappeared in the revision, though the hypothesis named it. The verifier checks what *is* in the brief, not what *should* be. A completeness check against the hypothesis is an open gap.

## Try it

```bash
uv run uvicorn yarn.api.app:app --port 8000        # then open http://localhost:8000, mode "Investigate"
curl -N -X POST localhost:8000/investigate -H 'content-type: application/json' \
  -d '{"task": "Build a who'"'"'s-who of everyone charged in the SDNY case, with roles and statuses."}'
uv run python -c "from yarn.evaluation.agent import run_agent_eval as r; print(r()['summary'])"   # about $1
uv run pytest tests/test_agent.py
```

In the UI, watch the board while the trace runs. Each tool result pulses the cards and threads it touched, and the highlight grows into the region the agent explored. When the brief arrives, only the cited threads stay lit.

## The running question

*"What links the Super Micro indictment to Alice Huang? Trace the chain and give each link's status."* This run is from the build, on the first corpus. The agent used 6 tool calls (graph_path, three graph_neighbors, two searches, the last one a disconfirming search for denials) and 9 model calls, 97k tokens, 74 s. It passed verification after one revision.

> **Chain from the Super Micro indictment to Alice Huang.** The link runs through Megaspeed. The sources I retrieved do not show Alice Huang being named or charged in the indictment.
>
> 1. **Original case.** Prosecutors charged Super Micro co-founder Wally Liaw and Steven Chang in March 2026. They allege a scheme to divert about $2.5 billion of servers with Nvidia GPUs to China [cl_4f089f6183d0]. Liaw has pleaded not guilty [a_c97f47e953c5_c004].
> 2. **Superseding indictment (8 Dec 2026, SDNY).** It adds Shuwei "Sam" Shao. Prosecutors allege he worked with Liaw and Chang to divert servers to China "on behalf of, among others, Megaspeed and its customers" [a_bae3eb36d0d0_c001]. Shao is charged as having acted for Megaspeed [cl_928ec9783079]. …
> 3. **Super Micro's response.** Super Micro says Megaspeed failed its compliance process, was blocked in February 2025 and was never a customer. It calls the defendants "rogue individuals" [a_8d3e0ee78bb7_c001].
> 5. **Alice Huang → Jensen Huang.** Jensen Huang has admitted a personal relationship with her [cl_cbbe694f322c].
> 6. **Intelligence allegation.** US officials allege she is a Chinese intelligence asset [cl_efb3d3310851]. Beijing disputes this [cl_efb3d3310851]. Nvidia pushed back on the reporting [a_aa1627d20a5f_c000].
>
> All defendants are presumed innocent. The indictment alleges conduct on behalf of Megaspeed, not by Alice Huang [a_bae3eb36d0d0_c001].
>
> *Open questions:* Is Alice Huang referenced in the indictment? Her own response was not found. Conflicting Megaspeed–Nvidia purchase figures were not reconciled.

The statuses are right: charged, pleaded not guilty, admitted, alleged by officials and disputed. The agent also volunteered that Alice Huang isn't named in the indictment, which Chapter 7's single-shot answer never said. But link 4, *Alice Huang was a Megaspeed executive (confirmed)*, is the one that joins the two halves, and it's missing. The graph path from tool call 1 had it. This is the clearest argument in the book for a completeness check: every edge of the hypothesis's path should appear in the brief or be explicitly dropped.

## Interview drill

1. **What's the difference between a RAG pipeline and an agent, concretely?** *Who decides the next retrieval. In RAG, code decides: retrieve once, then generate. In an agent, the model decides, one tool call at a time, based on what the last call returned. The mechanics are the same API call in a loop. What changes is that the control flow is now data the model produces, so you need budgets, guards and verification at the boundaries.*
2. **How do you make an agent follow a method reliably?** *Turn the steps you care about into tools, and check them in code. Here `submit_draft` refuses until a hypothesis exists and at least one call has followed it. Leave the steps that only help the model (how many searches, which tool first) to the prompt. Measure compliance from the event log.*
3. **Your agent cites sources. How do you know the citations are real?** *Three checks. (1) The id must have been returned by a tool in this run, or it's flagged as unknown. (2) A separate verifier reads each sentence beside the text of the ids it cites. (3) Unsupported sentences get one revision, then they're cut and the brief says so. The verifier shares no context with the author.*
4. **Would more tool calls improve recall?** *Not here. On the first corpus, forcing 8+ calls raised cost 60% and lowered checklist coverage from 0.84 to 0.80. One task gained a fact, another lost two it had found before. Doubling the corpus had a similar effect without any change to the agent: coverage 0.84 → 0.66. The bottleneck is what each tool call puts in front of the model, not how many calls it makes. Measure before you raise a budget.*
5. **What breaks first at 100 times the data?** *Context per tool call. With 10,000 claims, `graph_neighbors("Megaspeed")` returns thousands, and 7,000 characters of it is a random slice. Tools must rank and aggregate: top-k by relevance to the current sub-question, then "and 4,200 more" with counts by status. The next thing to break is the verifier's input, since every cited passage is pasted in. Use claim-level quotes rather than whole chunks. Cost scales with tool calls × context, so cache tool results per (tool, args, data version).*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Agent loop | Model call → run tool calls → append results → repeat, until no tool call or the budget runs out | 08 |
| Control tool | A tool that reads nothing and exists so a reasoning step arrives as a typed event (plan, hypothesis, draft) | 08 |
| Disconfirmation | Looking for evidence against your current hypothesis before concluding | 08 |
| Verifier | A separate model call that checks each sentence against the text it cites | 08 |
| Tool budget | Limits on tool calls, tokens and time for one agent run | 08 |
| Server-sent events (SSE) | A one-way HTTP stream of `event:`/`data:` messages from server to browser | 08 |
| Guardrail | A check outside the model that blocks unsafe or invalid actions (here: read-only Cypher) | 08 |
