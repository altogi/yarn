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

The latest run (`eval/results/answers_2026-12-22T084721.json`, `REASON_MODEL` = Sonnet 5.5) covers all 60 gold questions on the corpus of 164 headlines. The first 30 questions were written before the system existed. The other 30 were added afterwards, about people and events the first set doesn't touch ([Chapter 5](05-hybrid-and-eval.md) explains why). The last column is the original 30 on the first corpus of 82 articles, as measured when this chapter was first written.

| Metric | All 60 | Original 30 | Added 30 | Original 30, first corpus |
|---|---|---|---|---|
| Citation precision (strict / lenient) | **0.935** / 0.967 | 0.930 / 0.965 | 0.940 / 0.970 | 0.880 / 0.937 |
| Citation coverage | 0.684 | 0.670 | 0.700 | 0.653 |
| Invented citation ids | 0 | 0 | 0 | 0 |
| Abstention accuracy (unanswerable questions) | **8/8** | 4/4 | 4/4 | 4/4 |
| False abstentions (answerable questions) | 6 | 2 (q22, q26) | 4 (q38, q46, q48, q50) | 2 (q24, q26) |
| Status language kept | **59/60** | 29/30 | 30/30 | 29/30 |
| Answerable questions: correct / partial / incorrect | **44 / 4 / 4** of 52 | 23 / 3 / 0 of 26 | 21 / 1 / 4 of 26 | 22 / 4 / 0 of 26 |

Three things to read from it:

- **The original questions held up on a corpus more than twice the size.** 23 correct against 22, precision 0.93 against 0.88. Both differences are inside the judge noise measured below, so the honest reading is "no worse".
- **The added questions produced the first wrong answers.** All four are the same failure: the answer says the sources lack a fact that they contain. The model never invented anything. It abstained when it shouldn't have.
- **Three of those four are retrieval failures.** For q38 (Alibaba renting capacity), q46 (who vetted customers) and q48 (prosecutions not linked to Megaspeed), none of the passages graded "answers it" reached the top 10, so the context really didn't hold the answer. Given that context, abstaining was the right behaviour. Only q50 had an answering passage in the context (1 of 3) and still said the sources were silent.

That changes which number to watch. On the first 30 questions "false abstentions" looked harmless: both answers were judged correct and the flag was only over-cautious. On the added questions it is the system's main failure, and it starts in retrieval, not in the prompt.

**How noisy is that?** This was measured during the build, on the first corpus. I ran the full set four times on Sonnet while fixing things. One of those changes was cosmetic: it only fixed how bold text was split into sentences, and the answers were the same:

| Run | Change | Precision | Status OK | Correct |
|---|---|---|---|---|
| 07:55 | prompt: cite every sentence; "charged" rule | 0.918 | 30/30 | 24 |
| 07:57 | judge input only (bold no longer stripped) | 0.874 | 29/30 | 25 |
| 08:00 | "charged: alleged in a charging document" | 0.886 | 29/30 | 23 |
| 08:05 | graph rebuilt after the date fix | 0.887 | 29/30 | 23 |
| 08:16 | deterministic claim order | 0.880 | 29/30 | 22 |

Re-judging *the same answers* moved precision by 0.044 and correctness by a question. So differences below ~0.05, or one or two questions, are judge noise, not progress. Chapter 5 found the same about retrieval deltas, and fixed it with a bootstrap. The four incorrect answers on the added questions are well outside that noise. The gap between 0.93 and 0.94 precision on the two question sets is not.

**What it cost.** During the build, Phase 7 made 324 LLM calls for $6.41 at list prices: Opus 5.5 before the API limit, then Sonnet 5.5 across five full runs and development. The two later runs cost $0.96 (the original 30 on the larger corpus) and $0.90 (the added 30), so a full Ask + judge run of 60 questions on Sonnet costs about $1.90 when nothing is cached, and $0 when it is.

**Where the misses are:**
- **Coverage (0.68) is still the weakest number.** Sonnet writes a summary opening ("The link runs through Megaspeed…") and puts the citations on the bullets below. The rule says to cite those sentences too. It helped during the build (0.63 → 0.70) but didn't close the gap. Precision is computed only over cited sentences, so uncited summaries don't hurt it. That is exactly why coverage has to be reported next to it.
- **The four incorrect answers (q38, q46, q48, q50)** are described above. Two of them miss the same fact: more than $800 million of Nvidia technology still reached Megaspeed's Malaysian unit after Nvidia's no-sell listing. q50 asks for it directly, and q54 (partial) needed it to show the conflict.
- **q17 (partial on both corpora, in every run)** again leaves out Malaysia's MITI probe of Speedmatrix. With 35 passages graded "answers it" for this question, the top 10 fills up with the US and Singapore investigations.
- **q16 and q22 (partial).** q16 lists Malaysia and China but leaves out Indonesia. q22 gives Nvidia's company statement instead of Jensen Huang's own words ("groundless speculation").
- **The status slip moved.** On the first corpus it was q18: extraction gave `Megaspeed DIVERTED_TO China` the status `charged`, because the indictment alleges it, though Megaspeed isn't a defendant. On this run q18 is clean. The one flag is q06 ("Huang Le"), where the answer says Jensen Huang "admitted a relationship" and cites a claim that only records the relationship. The answer was still judged correct.
- **q19, the temporal question that used to be partial, is now correct.** The answer now gives the board's earlier position in the words of three outlets.

### The questions this chapter must answer

These are verbatim from the latest run. They're the system's output, not my rewriting. The bracketed ids are clickable chips in the UI. The last one, q46, is one of the four wrong answers.

#### q13 · What links the Super Micro indictment to Alice Huang?

> The link runs through Megaspeed, and the sources describe it as indirect and alleged.
> 
> - **Alice Huang and Megaspeed:** Alice Huang is a former Megaspeed executive, and Megaspeed is the Singapore company she worked for between 2023 and 2025. [K24][C2] Her relationship with Nvidia CEO Jensen Huang led to his 11-day resignation. [C3]
> - **Megaspeed and the indictment:** The DOJ alleges that Shuwei "Sam" Shao, a Chinese executive, worked for Megaspeed. [K21] Prosecutors allege he conspired with Super Micro cofounder Yih-Shyan "Wally" Liaw and Ruei-Tsang "Steven" Chang to divert servers with Nvidia chips to China on behalf of Megaspeed and its customers. [C7][C4] Fortune said the indictment appears to be the first official law-enforcement link between Megaspeed and chip-smuggling allegations. [C7] It also said the indictment appears to connect the earlier Super Micro charges to Megaspeed. [C7]
> - **Other links:** A short-seller report cited by Fortune alleges possible smuggling links between Supermicro, Nvidia and Megaspeed. [C6] Megaspeed has denied wrongdoing. [C6] Alice Huang is reportedly under investigation over alleged links to Chinese AI companies that may have violated export rules. [C2]
> 
> None of the sources say Alice Huang is charged in the Super Micro case. Her only named tie to it is her past role at Megaspeed. [C7]

*Abstained: no · judged **correct**, status language kept · 7 citations · missing: No source says Alice Huang is named in or charged in the indictment, or that she personally took part in the Super Micro diversion.*

#### q23 · How much Nvidia hardware did Megaspeed buy?

> Sources give different figures, and none settles a single total. Each figure is below with its source:
> - **~$2 billion:** The New York Times reported in October 2025 that Megaspeed spent roughly $2 billion on Nvidia AI processors. [C1][K11]
> - **$3.2 billion:** One source reported this figure, first reported 2025-10-10. [K20]
> - **$4.8 billion or more:** The New York Times reported more than $4.8 billion over the past two years. About $2 billion of the chips were reportedly installed in data centers in Malaysia and Indonesia. [C3][K17][K25]
> - **At least $4.6 billion:** Bloomberg reported this figure. [K23]
> - **$13.3 billion:** Reuters reviewed internal contract approvals that totaled about $13.3 billion. This figure includes deposits, amendments, financing and overlapping transactions. Reuters said it is not Nvidia's or Megaspeed's revenue or the value of chips actually sold. [C5][K13]
> - **More than $800 million:** The Times reported this figure, citing shipping records. [K10][K8]
> - **Specific order:** In July 2025, Megaspeed's subsidiary Speedmatrix ordered 249 GB300 modules for $804 million from Aivres Systems. [C5]
> 
> Megaspeed denies wrongdoing. [C5]

*Abstained: no · judged **correct**, status language kept · 11 citations · missing: No source gives a single definitive total of hardware actually purchased. The figures differ in scope and time period.*

#### q24 · Was Alice Huang a Chinese intelligence asset?

> **No source establishes that she was; it is alleged and disputed.**
> - US officials allege it. The New York Times, citing people briefed on the surveillance, reported that US intelligence agencies suspected she passed commercial information to Beijing [C1][K18]. A classified Rubio memo reportedly indicated the MSS had recruited her, "potentially as an asset" [C2][K4].
> - Other US assessments are weaker. Reuters' sources said the FBI assessed that US intelligence does not show she is an officer or asset of Chinese intelligence [C2]. The CIA said the reporting does not clearly show she had sensitive national security information or was passing it to China, but it left open that new evidence may emerge [C2]. The CIA also reportedly judged that she was in touch with China's spy agency because Chinese law requires citizens to cooperate [C9]. DNI Jay Clayton said it was unclear whether she was an asset [C9].
> - Denials: the Chinese embassy called the allegations "groundless smears and slanders" [C1]. Jensen Huang told Congress he did not believe she was an asset [C3][C6]. TweakTown noted that the claims rest on the Times' anonymous sources and remain unproven [C4].
> - Singapore: a WSJ query said Singapore's intelligence agency suspected she was an MSS asset [K17]. Singapore's government said it never said this and that it conducted no such investigation of her [C7].

*Abstained: no · judged **correct**, status language kept · 10 citations · missing: No source gives confirmed proof, a charge or a finding that she was an asset. Reuters could not determine the details of the intelligence reports.*

#### q25 · Did Singapore investigate Alice Huang?

> **Yes, for suspected server-declaration offences, but not for espionage.** Singapore's Ministry of Home Affairs (MHA) confirmed that police and Customs investigated Huang over possible false declarations in server purchases. They investigated her because she was then Megaspeed's CEO, chairperson and a key controller. [C5][K8]
> - MHA said she was not based in Singapore and was not investigated for espionage. [C5][C3]
> - Her passport was impounded on 24 June 2025 to secure her attendance, and police interviewed her that day. [C5]
> - MHA said police concluded there was insufficient evidence she committed offences over the declarations. [C3][C4]
> - She did receive a stern warning. MHA said police assessed that she gave information she knew to be inaccurate, to downplay her role. [C3][C4]
> - PM Lawrence Wong said on 24 Nov 2026 that Singapore took her in and investigated her. He said she was released because there was no basis for further prosecution. [C9][K10]
> - **Disputed point:** Singapore denied the WSJ account that it separately investigated her China ties or suspected her of being an intelligence asset. It said no such investigations took place. [C7] The WSJ had reported that Singapore's intelligence agency suspected her of being a Chinese Ministry of State Security asset. [K12]

*Abstained: no · judged **correct**, status language kept · 8 citations*

#### q27 · What sentence did Wally Liaw receive?

> No source reports a sentence for Wally Liaw. He hasn't been convicted. Prosecutors charged him in an indictment unsealed in March 2026 [K2][C9]. A DCD report (2026-10-01) says he pleaded not guilty [C7]. Fortune (2026-11-11) reports his trial was pushed back from November 2026 to March 2027 [C8]. A WJLA report (2026-12-08) describes him as awaiting trial [C6]. The 20-year, five-year and five-year figures in the sources are statutory maximums for the three counts, not a sentence he received [C4].

*Abstained: yes · judged **correct**, status language kept · 6 citations · missing: No source reports a verdict, plea deal or sentence for Liaw. The latest sources say he is awaiting trial.*

#### q19 · What had Nvidia's board said about reinstating Huang before 23 November 2026?

> Before the Nov. 23 reinstatement, the board had said it did not intend to reinstate Huang and would seek a new leader.
> - Fortune and AOL report that the board reversed course on Nov. 23, "just days after announcing that it did not intend to do so" [C7][C8][C9].
> - AP reported that the board had rejected Huang's offer to return days earlier [C6].
> - Reuters said the board reversed its decision despite "assurances that it would seek a new leader" [C10].
> - Huang had resigned on Nov. 12, and CFO Colette Kress became interim CEO [C4][C8].
> 
> The sources don't give the date or exact wording of the earlier board statement.

*Abstained: no · judged **correct**, status language kept · 6 citations · missing: The date and exact wording of the board's earlier statement that it would not reinstate Huang.*

#### q46 · Who at Nvidia was responsible for vetting customers such as Megaspeed?

> The sources don't name any Nvidia employee or team responsible for vetting Megaspeed. They do say a little about how Nvidia described its vetting.
> 
> - At a congressional hearing, Rep. Kim asked Jensen Huang what vetting Nvidia did before signing Megaspeed as a cloud partner in November 2023. Huang defended the partnership and called Megaspeed a "customer of a customer." He said Nvidia evaluates smaller providers for technical and financial capacity. [C8]
> - Huang also said knowing "our customers' customers is harder to do." McCormick asked him, "Were you even trying?" [C8]
> - Treasury Secretary Scott Bessent publicly asked whether Nvidia knew its client and whether it made a robust effort to prevent leakage to pass-through shell companies. [C3]
> - Nvidia put Megaspeed on its "no sell" list in June 2025, according to the Commerce and Justice Departments' joint statement as TechPowerUp reported it. [C10]

*Abstained: yes · judged **incorrect**, status language kept · 3 citations · missing: No source identifies the specific Nvidia executive, department or compliance team responsible for customer vetting.*


Read them as an analyst would. q23 keeps six figures and one single order apart, with a source for each, and says why the $13.3 billion can't be read as sales. q24 never says "she was". On the larger corpus it also has the weaker US assessments (FBI, CIA, the DNI) next to the allegation, which the first corpus didn't contain. q25 separates the false-declaration probe (confirmed) from the espionage investigation Singapore denies. q27 abstains, but still tells you everything the sources do establish, including that the 20-year figure is a statutory maximum. q19 uses articles from 23 November for what the board had said days earlier.

q46 is what failure looks like. The answer is fluent, cited and careful, and it is wrong: several articles name Nvidia's general counsel, Tim Teter, as the person responsible for customer checks. None of those passages was in the ten the model saw. Nothing in the answer tells a reader that. The "missing" line reads as a fact about the sources when it is a fact about the search.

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

*What links the Super Micro indictment to Alice Huang?* Chapter 6 answered it with two clicks. Now the system answers it in words (q13 above): **Megaspeed is the link, and the link is indirect.** Alice Huang is a former Megaspeed executive. The December superseding indictment alleges that Shao diverted servers on behalf of Megaspeed and its customers. She isn't named or charged in it, and the answer says so. Each hop carries its status. On the board, the threads the answer cites pulse, and the ones on the path stay lit.

The answer on the first corpus also carried Supermicro's denial (that Megaspeed failed its compliance process and was never a customer). This one doesn't: with more articles competing for ten slots, that passage dropped out. The answer is still judged correct, but it is a smaller version of the q46 problem.

What it can't yet do is *investigate*: decide it needs a second search, notice a denial it hadn't looked for, check its own draft. That's Chapter 8.

## Interview drill

1. **How do you stop a RAG system from stating allegations as facts?** *Three layers. The data keeps status per claim, derived from the evidence and never upgraded. The context hands the model that status in words ("alleged_by_officials; per US officials; disputed by Beijing"). The prompt maps each status to its verb. Then you measure it: a per-answer status check, 59/60 here.*
2. **What's citation precision, and why isn't it enough on its own?** *The share of cited sentences that their own citations support: 0.94 here. It ignores uncited sentences, so a model that cites only what it is sure of scores well. Report coverage next to it (0.68 here). And neither sees a wrong abstention: four answers here were well cited and wrong, because the passage with the answer never reached the model.*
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
