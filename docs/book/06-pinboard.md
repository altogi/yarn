# 06 · The pinboard

## Where we are

[Chapter 5](05-hybrid-and-eval.md) left us with a measured search stack and a claim graph in Neo4j. Everything so far lives behind a CLI. This chapter puts it on a board: an API that serves the graph, the headlines and the evidence, and a one-screen web app where each thread can be pulled to show where it came from.

![The board after clicking the Dec 8 DOJ release](../img/pinboard-dec8.png)

## What this chapter adds

```mermaid
flowchart LR
  subgraph files [pipeline outputs]
    C[(claims.jsonl<br/>entities · articles)]
  end
  subgraph neo [Neo4j]
    V[(vector + full-text<br/>YARN graph)]
  end
  C --> S[Store<br/>in-memory snapshot]:::new
  S --> D["derive(as_of)<br/>status · n_sources · disputed"]:::new
  D --> API[FastAPI §10<br/>/graph /articles /entities /edges /search]:::new
  V --> API
  API --> W[React + Cytoscape<br/>rail · board · drawer · timeline]:::new
  W --> PW[Playwright smoke test]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### What the API serves, and from where

| Endpoint | Source | Notes |
|---|---|---|
| `GET /graph?as_of=&min_status=` | in-memory snapshot + `derive()` | 74 nodes / 109 edges today; 48 ms cold, 2–4 ms after |
| `GET /articles?from=&to=` | snapshot | 70 headlines (82 articles minus 12 syndicated copies folded under their originals) |
| `GET /articles/{id}` | snapshot + `data/raw/text` | summary, ≤ 3 excerpts, evidence spans, entity/claim/edge ids, local text |
| `GET /entities/{id}` | snapshot | claims grouped by predicate, both directions |
| `GET /edges/{id}/evidence` | snapshot | supporting and disputing quotes with outlet, date, url, offsets |
| `GET /search?q=&mode=&debug=` | Neo4j + models | every intermediate score per hit, linked entities, paths |
| `POST /ask`, `POST /investigate` | — | 501 until Chapters 7 and 8 |

Every route also exists under `/api/…`. The contract in §10 puts `/graph` at the root, but the web app is served from the same origin, and a single-page app owns `/`. Mounting the same router twice gives both without a proxy.

### The board needs time travel

The timeline slider replays the story: *"the board shows only claims first reported on or before that date."* It isn't enough to hide edges whose `first_reported_at` is later. An edge's **status** also changes over time. Shao's `CHARGED_IN` doesn't exist before 8 December 2026. Liaw's charge has existed since March. The Huang–Huang relationship enters the board on 12 November 2026 as `reported`, and Jensen Huang's own admission (`admitted`) appears from 17 November. And `n_sources` grows as more outlets report the same fact.

So the board isn't a filter over YARN edges. It's a **re-derivation**: take every piece of evidence published on or before `as_of`, then recompute each claim's status (max over evidence), sources, denials, value conflicts, and finally the YARN edges. In Chapter 4 that logic was inside `build_graph()`. This chapter pulls it out into a pure function:

```python
def derive(claims, syndicated=None, as_of=None) -> (claims, yarn):
    visible = lambda e: as_of is None or (e["published_at"] and e["published_at"] <= as_of)
    ...  # filter evidence, then the same status / n_sources / disputed / YARN rules as before
```

`pin load` calls it with `as_of=None` and writes the result to Neo4j. The API calls it with the slider's date. The refactor was checked by diffing `claims.jsonl` and `yarn.jsonl` before and after (identical), and a test asserts that the API's edge ids equal Neo4j's YARN ids. The story in numbers: 33 threads by the end of 2025, 63 by 4 June 2026, 80 on 12 November 2026 (the day of the MHA statement), 109 today. (These are the numbers after the date fix in Chapter 7; before it, a misdated transcript put two later threads on the board from 1 November.)

**Why in memory and not Cypher?** It can be done in Cypher: filter `SUPPORTED_BY` by the article's date and aggregate. But the rules (status ranks, outlets of originals only, amount-parsed value conflicts) already live in tested Python. Writing them twice invites drift, and at 155 claims a full re-derivation takes ~3 ms. Neo4j still does what it's best at: vector and full-text search, neighbourhoods and shortest paths.

### Cards and yarn in Cytoscape

Cytoscape.js draws nodes and edges on a canvas. The design spec (§3.2–3.3) maps onto its style properties:

- **Nodes** say what they are three ways at once (`cards.ts`): colour, shape and icon. People are amber circles with a **monogram** (no photos, ever: §5), companies blue squares, government bodies purple hexagons, court cases pink diamonds, places green octagons. Size is the number of mentions in the corpus, on a square-root scale. Text is drawn in Manrope, bundled via `@fontsource` so nothing is fetched from a font CDN. (The first version drew index cards on a corkboard in a typewriter font. It looked the part, but the labels were too small to read and every card was the same size. See "The redesign" below.)
- **Yarn**: solid red for `charged`, `confirmed_by_party`, `admitted`, `pleaded_guilty`, `convicted`; dashed red for `reported` and `alleged_by_officials`; dotted grey for any `INVESTIGATED_BY`; width `1.5 + log2(n_sources)`, so Alice Huang's 28-outlet executive edge is 6.3 px and a single-source edge is 1.5 px.
- **Conflict badge**: an edge label "!" drawn on a black rounded background at the edge's midpoint, shown when the edge is disputed or has conflicting values.
- **Placeholders** ("the U.S. Manufacturer") get a dashed border, as a visual reminder that the court papers don't name them.

### Highlighting

Exactly as §11 describes: add `dim` (opacity 0.15) to everything, remove it from the targets plus their endpoints, then `cy.animate({fit: {eles, padding: 80}})`. A headline lights up the article's entities and the YARN edges its evidence supports. A search lights up the entities mentioned in the result chunks and the edges whose claims those chunks support. Double-clicking a card lights up its 1-hop neighbourhood (`closedNeighborhood()`). Clicking the cork clears everything.

### Layout and memory

The first load runs **fcose** (force-directed with constraints) and saves every card's position in `localStorage`. Dragging a card saves again. Later loads, and every timeline slice, use the saved positions. Cards don't jump when the slider moves: yarn appears and disappears around fixed cards, which is what makes the replay readable. If new entities appear after a re-run of the pipeline, fcose places only them, holding the old cards fixed (`fixedNodeConstraint`).

## How it's built

| File | Lines | What it does |
|---|---|---|
| `yarn/graph/claims.py` | — | `derive()` extracted; YARN edges get stable ids `y_<sha1(s|p|o)>` |
| `yarn/api/store.py` | 228 | Snapshot of pipeline outputs; graph, article, entity and evidence views |
| `yarn/api/app.py` | 138 | Routes (§10), mounted at `/` and `/api`; serves `web/dist` |
| `web/src/Board.tsx` | 196 | Cytoscape, fcose, positions, highlight, hover tooltip, legend |
| `web/src/cards.ts`, `cyStyle.ts` | 142 | Card SVGs and the stylesheet |
| `web/src/Rail.tsx` | 64 | Headlines; expand to summary, excerpts, source, local text |
| `web/src/Drawer.tsx` | 230 | Entity, yarn evidence, article reader with `<mark>`, search + debug table |
| `web/src/Timeline.tsx` | 28 | Debounced (250 ms) date slider |
| `web/e2e/smoke.spec.ts` | 24 | The acceptance test |
| `tests/test_api.py` | — | 7 API tests |

The **retrieval debug panel** is the one for the interview: for each of the top 10, BM25 score and rank, dense cosine and rank, RRF, the cross-encoder logit, the graph boost and the final score, plus the linked entities and the paths found. "—" means the chunk wasn't in that retriever's top 50, so a hit with "—" in both columns came in through a graph path.

### The redesign

The corkboard was replaced after the first real use, for four reasons: labels were unreadable with the whole board in view, entity types were hard to tell apart, nothing but thread width showed magnitude, and the board felt static and cluttered.

- **Labels are placed like names on a map** (`sizeLabels` in `Board.tsx`). A label keeps a constant size on screen, whatever the zoom. Nodes are visited from most to least mentioned, and a label is shown only if its box doesn't overlap a label or node already placed. Zooming in makes room, so more names appear. Hovering always shows a tooltip with the name, type, descriptor and counts.
- **Two continuous magnitudes.** Node size is √mentions. Thread width is √sources, so 28 sources reads as much heavier than 3, not just "thick". Thread colour and line style give the status: solid red for charged, admitted or confirmed; dashed amber for alleged by officials; dashed grey for reported; dotted blue for under investigation.
- **Physics on drag** (`physics.ts`, about 100 lines, no library). While a node is dragged, three forces run each frame. Threads act as springs that pull once stretched past their resting length. Overlapping nodes push apart. Each node is weakly anchored to where it was. A node with many threads is heavier, and the node you drop stays where you put it. At rest all forces are zero, so the layout never drifts on its own.
- **Hover focus.** Hovering a node fades everything outside its neighbourhood. Clicking a type in the legend shows only that type.

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| Board endpoints from an in-memory snapshot + `derive()` | Time-sliced Cypher | One implementation of the status rules; ~3 ms per slice |
| Routes at `/` and `/api` | Vite proxy only; API on a subdomain | The §10 contract stays at the root; the built app needs no proxy |
| Card art as generated SVG | Image files; HTML overlays | No assets to ship; nodes stay canvas-fast; no photos of people |
| Fonts bundled with `@fontsource` | Google Fonts link | No third-party request from a local tool |
| Positions in `localStorage`, fcose once | Layout every load | Stable cards make the timeline replay readable |
| Double-click = highlight the 1-hop neighbourhood | Hide everything but a seed set | The board already shows the whole graph (74 cards); the useful gesture is focusing, not adding |
| Full article text in the drawer, local only | Never show it | §5 allows local full text; the UI defaults to summary + excerpt + link and shows text only on request |

## What went wrong

- **Port 8000 was taken** by another local process (not mine, and I left it alone). The default stays `8000` in the docs. The Playwright config and my preview use `YARN_PORT` (default 8077).
- **The first board was a postage stamp.** Cytoscape measured its container before the grid layout settled, so `fit()` used the wrong size. A `ResizeObserver` now calls `cy.resize()`.
- **Captions overflowed the cards.** The typewriter font is wide. Titles are clipped to 44 characters and descriptors to 24, and the full text is in the drawer.
- **The first smoke screenshot caught the board mid-animation.** The highlight was already correct (the test checks classes, not pixels), but the image for this chapter needed a 700 ms wait.
- **Two React lint warnings**: a ref written during render (handlers now update in a layout effect) and a synchronous `setState` in an effect (the fetch hook now keeps the key with the data, which also prevents a stale response from showing under a new selection).

## Try it

```bash
cd web && npm install && npm run build && cd ..
uv run uvicorn yarn.api.app:app --port 8000      # app at http://localhost:8000, API at /api and /
# development with hot reload: (cd web && npm run dev)  → http://localhost:5173 (proxies /api to :8000)
curl 'localhost:8000/graph?as_of=2026-06-04' | jq '.edges | length'     # 63
cd web && npx playwright test                    # the acceptance test
uv run pytest tests/test_api.py -q
```

Things to try on the board: expand the 8 Dec DOJ headline; click Shao's card; click the thick yarn from Alice Huang to Megaspeed (28 outlets); drag the timeline back to 2025 and watch the case disappear; turn on Retrieval debug and search "How is Jensen Huang connected to Sam Shao?"

![The timeline set to mid-2025: only threads first reported by then remain, and statuses are derived from the evidence published by that date](../img/timeline-2025.png)

![Dark theme](../img/board-dark.png)

## The running question

*What links the Super Micro indictment to Alice Huang?* On the board it's now a gesture, not a query. Expand the 8 December DOJ release in the rail: the case card lights up with Liaw, Chang, Shao and Sun, the Manufacturer placeholder, and Megaspeed via Shao's `ACTED_FOR` thread (solid red: `charged`). Alice Huang stays dark, because the DOJ release never names her. Double-click Megaspeed, and Alice Huang appears at the end of a thick red thread (`EXECUTIVE_OF`, confirmed by Singapore's own statement, 28 outlets). Click that thread and the drawer lists those quotes, each one click from its sentence in context.

Two hops, two clicks, and you can see how strong each hop is. The board doesn't yet *say* any of this. That is Chapter 7: an answer in words, with citations, that keeps "charged" and "confirmed" apart.

## Interview drill

1. **Why re-derive statuses for the timeline instead of filtering edges by date?** *Because status, source counts and disputes are functions of the evidence available at that date. Shao's charge, a relationship going from reported to admitted, a denial published later: a date filter on today's edges would show today's statuses in the past.*
2. **Why is the board served from memory when you have a graph database?** *The board is a 155-claim projection that's re-derived per date. The rules already live in tested Python, and a Cypher copy would drift. Neo4j does traversal, vector and full-text search. At 100× I'd move the derivation into the database or a materialised per-day table.*
3. **How do you show the analyst why a search result ranked where it did?** *The debug panel: per hit, each retriever's score and rank, the fused score, the reranker logit, the graph boost and the final score. A hit with no BM25 or dense rank came from a graph path, and you can see which.*
4. **How does the UI respect the sourcing rules?** *No photos (monograms), summaries and short excerpts by default, full text only locally and on request, every quote one click from its sentence and its source, paywalled articles metadata only, status shown on every claim, denials listed under the claim they dispute.*
5. **What breaks first at 100 times the data?** *The board itself: 7,500 cards is unreadable, and Cytoscape on canvas slows down past a few thousand elements. You'd need a query-first board (start from a search or an entity and expand), community-level summaries (Chapter 10), and server-side layouts. The in-memory snapshot grows to ~15k claims, still fine, but the per-request `derive()` should be cached per day.*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| API contract | The fixed set of endpoints and response shapes the UI depends on | 06 |
| Snapshot | In-memory copy of the pipeline outputs that the API serves | 06 |
| Time-sliced derivation | Recomputing claim status and edges from evidence published up to a date | 06 |
| Cytoscape.js | Graph-drawing library that renders nodes and edges on a canvas | 06 |
| fcose | Force-directed layout with constraints, used to place cards | 06 |
| Highlight (dim) | Fading everything except the elements of interest | 06 |
| Smoke test | A minimal end-to-end test that the main path works | 06 |
| Playwright | Browser automation used for the UI smoke test | 06 |
