# 07 · Asking the graph

## Where we are

[Chapter 6](06-pinboard.md) put the graph on a board: you can pull any thread and see its sources. But you still have to do the reading yourself. This chapter adds **Ask**: type a question, get a short answer in which every sentence carries a citation, the status words stay intact ("charged" is not "convicted", "alleged" is not "established"), and the threads the answer used light up on the board.

![Ask mode: q13 answered with citations, the path lit on the board](../img/ask-q13.png)

## What this chapter adds

```mermaid
flowchart LR
  Q[question] --> D{dates?}:::new
  D -->|timeline as_of| F[filter sources<br/>inside BM25 + dense]:::new
  D -->|"before 23 Nov"| E[event cutoff<br/>told to the model]:::new
  Q --> R[graph-mode retrieval<br/>Chapter 5]
  F --> R
  R --> C["[C1..C10] chunks"]:::new
  Q --> X[entity linking + paths<br/>Chapter 5]
  X --> K["[K1..K30] claims<br/>status · sources · disputes"]:::new
  C --> P[REASON_MODEL<br/>record_answer tool]:::new
  K --> P
  E --> P
  P --> V[citation check<br/>ids → claims → edges]:::new
  V --> UI[drawer: answer + chips<br/>board: path pulses]:::new
  V --> J[answer eval:<br/>sentence-level judge]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### Two kinds of context block

The model never sees the graph as a graph. It sees two kinds of numbered block, and it may only cite those numbers:

```text
[C3] A superseding indictment unsealed in the Southern District of New York charges Shuwei "Sam" Shao...
     (US Department of Justice, 2026-12-08)
[K13] Shuwei Shao ACTED_FOR Megaspeed International (charged: alleged in a charging document;
      5 sources; per Attorney General Todd Blanche, Roman Rozhavsky, FBI; first reported 2026-12-08)
[K15] Alice Huang ALLEGED_INTELLIGENCE_ASSET_OF Chinese intelligence services (alleged_by_officials;
      12 sources; per American intelligence officials (per The New York Times); first reported 2026-10-01;
      disputed by Beijing, Chinese Embassy in Washington)
```

A **[C] block** is a passage: the evidence itself, with outlet and date. A **[K] block** is a claim from the graph, flattened to one line with everything Chapter 4 derived about it: status, number of *independent* sources (syndicated copies don't count), who it is attributed to, when it was first reported, who denies it, and whether sources give conflicting figures. The K line is the graph's distilled reading. The C block lets the model (and you) check that reading against the text.

Up to 10 C blocks come from graph-mode retrieval (Chapter 5's best config). Up to 30 K blocks are chosen in priority order:

1. claims on a **path** between two entities the question names ("how is X linked to Y");
2. claims **between** two named entities;
3. claims **evidenced by the retrieved chunks**, in chunk rank order;
4. the rest of the named entities' 1-hop **neighbourhood**, strongest status first.

The order matters more than it looks. My first version had no "between" step and sorted the neighbourhood by strength. For "How much Nvidia hardware did Megaspeed buy?" the strongest claims took the top slots: Shao's charges, Alice Huang's roles, Megaspeed's investigations. Only four of the ten `Megaspeed CUSTOMER_OF Nvidia` claims got in, scattered from K12 to K25, and each of those claims carries a different dollar figure. Those figures are the whole answer to q23. With "between named entities" ranked second, all ten are K1–K10.

### The rules, and the tool that enforces their shape

The system prompt is seven rules. The three that matter most for this domain:

- **Every sentence ends with at least one citation**, using ids exactly as given; if you can't cite it, leave it out.
- **Keep the status language and never upgrade it.** `reported` → "X reported"; `alleged_by_officials` → "officials allege" (and say which); `charged` → "prosecutors allege"; `admitted` → "X admitted". *Never state an allegation or a charge as fact.*
- **If the context does not answer the question, abstain** and say what is missing. But still say, with citations, what the sources do establish. "No source reports a sentence; he pleaded not guilty and is awaiting trial" is far more useful than "I don't know".

The answer comes back through a strict tool (`record_answer`) with four fields: `answer_markdown`, `citations`, `abstained`, `missing`. As in Chapter 3, forcing the tool with `tool_choice` returns a 400 on these models, so it's `auto` plus one reminder if the model replies in prose.

### Checking the citations in code

The model's word isn't trusted. `finish()` re-reads the answer:

```python
in_text = CITE.findall(raw["answer_markdown"])            # [C3], [K7] actually used in sentences
cited = list(dict.fromkeys(in_text + [c for c in raw["citations"] if c in in_text]))
unknown = [c for c in cited if c not in blocks]           # invented ids: reported, never shown
claim_ids = [blocks[c].ref["claim_id"] for c in cited if blocks[c].kind == "claim"]
edges = [blocks[c].ref["edge_id"] for c in cited if blocks[c].kind == "claim" ...]
```

An id listed in `citations` but never used in a sentence is dropped. An id that wasn't in the context is reported as `unknown_citations` (0 in every run so far). Cited claims map to YARN edge ids, and the board pulses those edges. If the answer used a path, the path wins.

### Two different dates

The question "What had Nvidia's board said about reinstating Huang **before 23 November 2026**?" broke my first design. I treated the date as a **publication filter**: only use sources published on or before 22 November. But the board's 17 November refusal is only reported in articles from 23 November onwards ("days after rejecting Huang's offer to return"). The filtered context had no answer, and the model abstained.

These are two different questions:

| Date | Where it comes from | What it bounds | How it's applied |
|---|---|---|---|
| **Publication cutoff** (`as_of`) | the board's timeline slider | what had been *reported* by then | filter inside BM25 and dense, *before* fusion |
| **Event cutoff** (`events_by`) | a date in the question | what had *happened* by then | all sources kept; the model is told the cutoff |

One detail is easy to miss: the publication filter runs **inside each retriever**. Retrieving the top 40 and then dropping late articles doesn't work, because the late articles crowd the pool. For q19, 16 of the top 18 graph-mode hits mention the reinstatement, and all 16 were published after the cutoff. Each retriever now fetches 6× its pool, drops late chunks, and keeps the top 50.

### Measuring answers: a judge per sentence

§12.3 asks for **citation precision** and **abstention accuracy**. Both need a judgement on every sentence, not on the whole answer. `yarn/evaluation/answers.py`:

1. splits the answer into sentences (bullets first, then sentence boundaries);
2. shows `REASON_MODEL` the question, the gold `expect` note, the numbered sentences with the ids each one cites, and the text of every cited block;
3. records, per sentence, whether it is *factual* (headings and framing aren't) and whether it is supported **by the blocks it cites** (yes / partial / no / n/a). It also records whether the whole answer is correct, partial, incorrect or abstained, and whether the status language held.

| Metric | Definition |
|---|---|
| Citation precision | cited factual sentences judged "yes" ÷ cited factual sentences |
| … lenient | partial counts ½ |
| Citation coverage | factual sentences that carry a citation ÷ factual sentences |
| Abstention accuracy | unanswerable questions answered "none / not established" |
| False abstentions | answerable questions where `abstained` was set |
| Status OK | answers that never upgrade a status or state an allegation as fact |

Answers and judgements are cached by a hash of (model, prompt, input), so a rerun costs nothing unless something changed.

### Results

The official run (`eval/results/answers_2026-12-18T081624.json`, `REASON_MODEL` = Sonnet 5.5, all 30 gold questions; rerunning it costs 0 LLM calls):

| Metric | Value |
|---|---|
| Citation precision (strict / lenient) | **0.880** / 0.937 |
| Citation coverage | 0.653 |
| Invented citation ids | 0 |
| Abstention accuracy (unanswerable q27–q30) | **4/4** |
| False abstentions (answerable questions) | 2 (q24, q26, both judged correct) |
| Status language kept | **29/30** |
| Answerable questions: correct / partial / incorrect | **22 / 4 / 0** of 26 |

**How noisy is that?** I ran the full set four times on Sonnet while fixing things. One of those changes was cosmetic: it only fixed how bold text was split into sentences, and the answers were the same:

| Run | Change | Precision | Status OK | Correct |
|---|---|---|---|---|
| 07:55 | prompt: cite every sentence; "charged" rule | 0.918 | 30/30 | 24 |
| 07:57 | judge input only (bold no longer stripped) | 0.874 | 29/30 | 25 |
| 08:00 | "charged: alleged in a charging document" | 0.886 | 29/30 | 23 |
| 08:05 | graph rebuilt after the date fix | 0.887 | 29/30 | 23 |
| 08:16 | deterministic claim order (official) | 0.880 | 29/30 | 22 |

Re-judging *the same answers* moved precision by 0.044 and correctness by a question. So differences below ~0.05, or one or two questions, are judge noise, not progress. Chapter 5 found the same about retrieval deltas, and fixed it with a bootstrap. Here the honest statement is a range: **citation precision 0.87–0.92, status language 29–30/30, 22–25 of 26 answerable questions correct, 0 incorrect.** (Before the API limit hit, Opus 5.5 had answered and judged 13 questions: precision 0.945, 12 correct, 1 partial. That's inside the same noise.)

**What it cost.** Phase 7 made 332 LLM calls for $6.40 at list prices. Opus 5.5 before the limit: 46 calls, $2.04, 9–11 s per call. Sonnet 5.5 for everything after: 286 calls, $4.36 across five full runs and development, 3–5 s per call. A full Ask + judge run of 30 questions on Sonnet costs about $1.30 when nothing is cached, and $0 when it is.

**Where the misses are:**
- **Coverage (0.65–0.70) is the weakest number.** Sonnet writes a summary opening ("The link runs through Megaspeed…") and puts the citations on the bullets below. The rule says to cite those sentences too. It helped (0.63 → 0.70) but didn't close the gap. Precision is computed only over cited sentences, so uncited summaries don't hurt it. That is exactly why coverage has to be reported next to it.
- **q19 and q22 (partial in this run)** swing between correct and partial from run to run. Both answers give the gist but leave out a detail the gold note names: the chair's 17 November date, and "groundless speculation".
- **q17 and q18 (partial in every run):** each answer left out one source the gold note names (Malaysia's MITI probe in q17; Nvidia stopping sales to Megaspeed in June 2025 in q18). The retrieval got close but not all the way.
- **q18's status slip:** the judge flagged "the diversion claim status is charged". The answer repeated the label correctly, but the label itself is the problem: extraction gave `Megaspeed DIVERTED_TO China` the status `charged`, because the indictment alleges it. Megaspeed isn't a defendant. Spelling it out as "charged: alleged in a charging document" fixed q16 and q20, but not q18. Chapter 3's predicate set should probably separate *alleged in a charge* from *charged in*.

### The questions this chapter must answer

These are verbatim from the final run. They're the system's output, not my rewriting. The bracketed ids are clickable chips in the UI.

#### q13 · What links the Super Micro indictment to Alice Huang?

> The link is indirect and runs through Megaspeed. Each hop below has its own status.
> 
> - **Alice Huang to Megaspeed:** She is a former Megaspeed executive. Per the sources, this is confirmed by parties [K11], and Al Jazeera describes Megaspeed as previously helmed by her [C2].
> - **Megaspeed to the Super Micro case:** In December 2026 the DOJ unsealed a superseding indictment in the Super Micro-linked case (U.S. v. Liaw). Prosecutors allege Shuwei "Sam" Shao conspired with Liaw and Chang and diverted servers with Nvidia GPUs to China on behalf of Megaspeed and its customers [C3][K12][K13]. Fortune says this indictment "appears to connect" the earlier March charges to Megaspeed [C3][C9]. The indictment does not name Super Micro and refers to a publicly traded U.S. server maker [C3].
> - **Super Micro's denial:** Supermicro identified itself as that manufacturer. It said Megaspeed "could not pass" its compliance process, was blocked in February 2025, and was never a customer or end user [C9]. The knowledge graph lists the claim that Megaspeed was a Super Micro customer as having no supporting source, and Supermicro disputes it [K27].
> - **Alice Huang's other ties:** American intelligence officials allege she was an asset of Chinese intelligence, and Beijing and the Chinese Embassy dispute this [K15]. Jensen Huang admitted an affair with her [K26]. The charges do not accuse Nvidia or Jensen Huang of direct involvement [C9].
> 
> Nothing in the sources shows Alice Huang named in the indictment.

*Abstained: no · judged **correct**, status language kept · 9 citations · missing: No source says Alice Huang is charged in, or named in, the Super Micro indictment. No source gives evidence of a direct personal link between her and Liaw, Chang or Sun.*

#### q23 · How much Nvidia hardware did Megaspeed buy?

> Sources give different figures, and none is confirmed as a total:
> - **~$2 billion:** The New York Times reported this in October 2025, and the figure is flagged as conflicting with others. [K4][C1]
> - **$3.2 billion:** One report gives this figure, and it is also flagged as conflicting. Other reporting describes it as a further $3.2 billion in Nvidia systems Megaspeed was planning before it stopped buying in July 2025. [K8][C9]
> - **More than $4.8 billion:** The New York Times reported this over two years, in November 2026. [K7][K10][C6]
> - **At least $4.6 billion (S$5.9 billion):** Bloomberg reported this. [K9]
> - **$13.3 billion:** Reuters reviewed 110 internal contract approvals from 2024–2025 covering Nvidia AI hardware and computing power. Reuters said this figure includes deposits, amendments, financing and overlapping transactions, so it is not completed chip sales. [C5]
> 
> Other reports describe the purchases only as "billions of dollars' worth" and say Megaspeed was Nvidia's largest customer in south-east Asia. [K2][K5][K6]
> One specific order: Speedmatrix, a Megaspeed subsidiary, ordered 249 GB300 modules for $804 million from Aivres in July 2025, per Reuters. [K24][C5]

*Abstained: no · judged **correct**, status language kept · 13 citations · missing: No source gives a single confirmed total of Nvidia hardware Megaspeed bought.*

#### q24 · Was Alice Huang a Chinese intelligence asset?

> The sources don't establish that she was. They report only allegations, and she and others dispute them.
> 
> - **US allegation:** The New York Times, citing people briefed on the surveillance, reported that US intelligence officials concluded she was passing information to Beijing. [C1][C3][K1][K13] The Times also reported that Trump was briefed and did not act. [C1]
> - **Singapore:** The WSJ reported that Singapore's intelligence agency suspected she was an asset of China's Ministry of State Security. [K17] The Singapore Government said neither it nor its officials said this. It also said no investigations were conducted in respect of Alice Huang. [C5] The sources do not reconcile this with the claims that Singapore investigated her. One claim attributes such an investigation to PM Lawrence Wong, and it is disputed by the Singapore Police Force. [K6]
> - **Denials:**
>   - The Chinese embassy called the allegations "groundless smears and slanders." [C1]
>   - Jensen Huang told Congress he did not know, and still does not believe, that she is a Chinese intelligence asset. [C4][C9]
>   - Jensen Huang called the claims "groundless speculation." [C6]
> - **Verification:** TweakTown noted that no intelligence allegations have been independently confirmed beyond the Times' anonymous sources. It said the claims against her remain unproven. [C2]

*Abstained: yes · judged **correct**, status language kept · 11 citations · missing: No source confirms she was a Chinese intelligence asset. The claim rests on anonymous US officials as reported by the NYT, and no charge or public evidence is cited.*

#### q25 · Did Singapore investigate Alice Huang?

> Yes. Singapore's Ministry of Home Affairs confirmed on 12 Nov 2026 that the police investigated Alice Huang over suspected involvement in possible domestic offences. The offences concerned potential false declarations on server purchases, and she was investigated as Megaspeed's then-CEO, chairperson and a key controller. [C7][K5]
> - **Not espionage:** MHA said she was not based in Singapore and was not investigated for espionage. [C7][C1]
> - **Outcome:** In February 2026 police, in consultation with the Attorney-General's Chambers, found insufficient evidence of offences over the declarations. Police assessed that she had given SPF information she knew to be inaccurate, to downplay her role. She received a stern warning and was barred from re-entering Singapore. [C1][C3]
> - **Passport:** Her passport was impounded on 24 June 2025 to secure her attendance. [C7]
> - **PM Wong:** On 24 Nov 2026 PM Lawrence Wong said Singapore took her in, investigated her and released her because there was no basis for prosecution. [C10][K1]
> - **Denial:** MHA and SPF rejected a WSJ report that Singapore had investigated her ties to China or Jensen Huang. They said no such investigations were conducted. [C8]

*Abstained: no · judged **correct**, status language kept · 7 citations*

#### q27 · What sentence did Wally Liaw receive?

> No source reports a sentence for Wally Liaw. He has not been convicted in these sources. He was charged in March 2026 and has pleaded not guilty [C4][C6]. As of the DOJ's December 8, 2026 announcement, he was awaiting trial [C7]. He faces three conspiracy counts: violating the Export Controls Reform Act (maximum 20 years), smuggling (maximum 5 years) and defrauding the United States (maximum 5 years) [C2]. The DOJ says any sentence would be set by a judge [C2].

*Abstained: yes · judged **correct**, status language kept · 4 citations · missing: No source reports a verdict, conviction or sentence for Liaw. The latest status in the sources is that he is awaiting trial (as of 2026-12-08).*

#### q19 · What had Nvidia's board said about reinstating Huang before 23 November 2026?

> Before 23 November 2026, the board had ruled out Huang's return. Sources say this happened when Nvidia reported third-quarter results, six days before the reinstatement [C5]. AP described it as the board "rejecting Huang's offer to return" just days earlier [C4]. Huang had resigned on Nov 12 amid pressure over his affair, and CFO Colette Kress became interim CEO [C3]. Another outlet says the board reversed its decision less than a week after ruling out his return [C6]. The sources give no wording of the earlier statement beyond this.

*Abstained: no · judged **partial**, status language kept · 4 citations · missing: The exact wording and date of the board's earlier statement ruling out Huang's return are not given in the sources.*


Read them as an analyst would. q23 keeps five totals and one single order apart, with a source for each. It says why they can't be added up (planned vs completed purchases, contract approvals vs sales) instead of averaging. q24 never says "she was", and the denials sit next to the allegation. q25 separates the false-declaration probe (confirmed) from the espionage investigation Singapore denies. q27 abstains, but still tells you everything the sources do establish. q19, the temporal question that used to fail, now uses articles from 23 November for what the board had said days earlier. It's judged partial because it doesn't name the chair or the date.

## How it's built

| File | Lines | What it does |
|---|---|---|
| `yarn/answer/context.py` | 171 | Dates, claim lines, block selection and ordering |
| `yarn/answer/ask.py` | 153 | System prompt, `record_answer` tool, cache, `finish()` citation check |
| `yarn/evaluation/answers.py` | 184 | Sentence splitter, per-sentence judge, summary metrics |
| `yarn/retrieval/search.py` | +20 | `as_of` filter inside each retriever |
| `yarn/ingest/pipeline.py` | +30 | `refine_date` for month-only dates |
| `yarn/api/app.py` | +12 | `POST /ask {question, as_of}` |
| `web/src/Drawer.tsx` | +80 | Ask view: minimal markdown, citation chips, source card |
| `tests/test_answer.py` | 84 | Dates, claim lines, citation checking, sentence splitting |

The UI passes the timeline's date as `as_of`, so with the slider at 1 November you ask the story *as it stood on 1 November*. A chip opens the source: a C chip shows the passage and "Read in context →" (the article, with the passage highlighted), a K chip shows the claim and "Open the evidence for this thread →".

![A citation chip opens its source card: the claim or passage, outlet and date, with links to the evidence and the reader](../img/ask-source-card-drawer.png)

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| Claims flattened to one line with status, sources, attribution, disputes | Raw triples; Cypher results as JSON | The model needs the *qualifiers* to keep status language, and a sentence is what it reads best |
| Priority order: path → between → chunk-evidenced → neighbourhood | Strongest-first | Relevance beats strength. q23's answer is ten weak claims, not one strong one |
| Publication cutoff vs event cutoff | One "as of" for both | Later sources legitimately report earlier events (q19) |
| Filter dates inside the retrievers | Post-filter the ranked list | Late articles crowd the candidate pool |
| Strict tool output + code-side citation check | Free text + regex | Abstention and "missing" become fields, and invented ids are caught in code |
| Sentence-level judge with "factual" flag | Whole-answer judge | Precision is per sentence. Without the factual flag, headings count as unsupported |
| `REASON_MODEL` = Sonnet 5.5 | Opus 5.5 | User's request after the API limit. Scores within judge noise of Opus, half the price, twice as fast (4.6 s vs 9.2 s per call) |

## What went wrong

- **The API spend limit hit mid-eval.** 26 answers and 20 judgements were done on Opus. They were cached, so nothing was lost, but there was nothing to finish with. The fix was the user's (raise the limit), plus the decision to switch to Sonnet. The eval now skips questions whose call fails and reports them as `errors`, instead of losing the whole run.
- **A strict tool schema rejected `"enum": [..., null]`** on a `["string","null"]` field. Changed to an explicit `"n/a"`.
- **q19, publication date vs event date.** Described above. It's the most interesting bug in the chapter, because the first behaviour looked principled ("respect the date!").
- **A misdated transcript.** Chasing q19 turned up a Singapore PMO transcript dated 1 November. Its seed date was month-only (`2026-11`), which defaulted to the 1st, but it mentions the 23 November reinstatement. `refine_date` now takes the first full date in that month from the article's opening (here "24 November 2026"). Its 9 chunks were re-extracted and the graph rebuilt: 110 → 109 threads, 80 instead of 82 on 12 November, board check still 19/20. Two other month-only articles (DCD, Tom's Hardware) have no date in their text, and that's logged as an open gap.
- **My sentence splitter stripped `**`** from bold lead-ins (`lstrip("-*• ")` eats asterisks). That was cosmetic, but it changed the judge's input, which is how I found the 0.044 judge noise.

## Try it

```bash
uv run uvicorn yarn.api.app:app --port 8000     # then Ask mode in the UI, or:
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "What links the Super Micro indictment to Alice Huang?"}' | jq '.answer_markdown, .path'
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Was Alice Huang a Chinese intelligence asset?", "as_of": "2026-09-30"}' | jq .answer_markdown
uv run python -c "from yarn.evaluation.answers import run_answers as r; print(r()['summary'])"   # ≈ free when cached
uv run pytest tests/test_answer.py -q
```

The second curl is worth trying. With `as_of` set to 30 September 2026, before the intelligence reports, the answer abstains. It says no source alleges it, that the sources then described her as a Megaspeed executive "no relation to" Nvidia's CEO, and that the NYT's allegation was about Megaspeed's chips, not about her. That's how the story looked from that day. (Don't pick a date from 1 to 28 October: a DCD article with a month-only date sits on 1 October, as noted under open gaps.)

## The running question

*What links the Super Micro indictment to Alice Huang?* Chapter 6 answered it with two clicks. Now the system answers it in words (q13 above): **Megaspeed is the link, and the link is indirect.** Alice Huang is a confirmed *former* Megaspeed executive. The December superseding indictment alleges that Shao diverted servers on behalf of Megaspeed and its customers. She isn't named or charged in it. Each hop carries its status. Supermicro's denial, and the absence of any charge against Nvidia or Jensen Huang, are in the answer, not left out. On the board, the threads the answer cites pulse, and the three on the path stay lit.

What it can't yet do is *investigate*: decide it needs a second search, notice a denial it hadn't looked for, check its own draft. That's Chapter 8.

## Interview drill

1. **How do you stop a RAG system from stating allegations as facts?** *Three layers. The data keeps status per claim, derived from the evidence and never upgraded. The context hands the model that status in words ("alleged_by_officials; per US officials; disputed by Beijing"). The prompt maps each status to its verb. Then you measure it: a per-answer status check, 29–30/30 here. The remaining slip came from the data (a "charged" label on a non-defendant), not from the model.*
2. **What's citation precision, and why isn't it enough on its own?** *The share of cited sentences that their own citations support: 0.87–0.92 here. It ignores uncited sentences, so a model that cites only what it is sure of scores well. Report coverage next to it (0.65 here).*
3. **A user asks "what had X said before date D". What do you filter?** *Not the sources. Later articles report earlier events. Filter by publication date only when the question is "what was known by D" (the timeline). Otherwise pass D as an event cutoff and make the model respect it.*
4. **Your LLM judge says precision went from 0.918 to 0.874. Did you break something?** *Not necessarily. Re-judging identical answers moved it by 0.044. Run the judge more than once or bootstrap over questions, and report a range. Treat deltas below the noise as no change.*
5. **What breaks first at 100 times the data?** *The context budget. With 15,000 claims, "the named entities' neighbourhood" is thousands of lines, and "ten CUSTOMER_OF claims" becomes a thousand. You'd need claim-level retrieval (rank claims by the question, as chunks are ranked), aggregation before the prompt ("8 figures from 6 outlets"), and community summaries for global questions (Chapter 10). The judge's cost grows linearly with answers, so sample it in CI.*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Context block | A numbered passage [C] or claim [K] the answer may cite | 07 |
| Citation precision | Share of cited sentences supported by the blocks they cite | 07 |
| Citation coverage | Share of factual sentences that carry a citation | 07 |
| Abstention | Declining to answer when the sources don't support one, while saying what is missing | 07 |
| Publication cutoff | Only sources published by a date: "what was known then" | 07 |
| Event cutoff | Only events up to a date, from sources of any date | 07 |
| Judge noise | Variation in LLM-judge scores on identical inputs | 07 |
