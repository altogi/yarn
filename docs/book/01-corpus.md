# 01 · Building a corpus

## Where we are

[Chapter 0](00-overview.md) set up an empty workshop: a repository, a Neo4j database in Docker, and a `pin` command whose subcommands all said "not built yet". This chapter fills the workshop with raw material: the news articles and official documents that every later layer (search, extraction, the graph, answers) will read.

## What this chapter adds

`pin ingest` turns a list of URLs into a clean, deduplicated, chunked corpus on disk: 79 articles with text (67 originals plus 12 syndicated copies), 3 paywalled metadata-only records, and 288 chunks, each with exact character offsets. Quality is enforced here: rate limits, robots.txt, a domain blocklist, and folding of syndicated copies so the same wire story isn't counted five times.

```mermaid
flowchart LR
  Y[seed_sources.yaml]:::new --> D[GDELT discovery<br/>allow/blocklist]:::new
  Y --> F[Polite fetcher<br/>robots, 1 req/s, cache]:::new
  D --> F --> C[Clean<br/>trafilatura / pypdf]:::new --> DD[Dedupe<br/>URL + shingles]:::new --> CH[Chunk<br/>paragraphs + offsets]:::new
  CH --> J[(articles.jsonl<br/>chunks.jsonl)]:::new
  J -.-> X[LLM extraction<br/>Ch. 3]
  J -.-> B[BM25<br/>Ch. 2]
  N[(Neo4j)]
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### A corpus is a set of decisions

A **corpus** is the fixed set of documents a system searches. Everything downstream inherits its biases: if a denial was never fetched, no retriever can find it and no answer can cite it. So ingestion is where the sourcing rules (§5 of the spec) bite first: primary documents (government releases, court filings) are preferred, paywalled outlets contribute metadata only, and content farms are blocked.

Our sources came from three places:

| Origin | Articles with text | How found |
|---|---|---|
| `seed` | 26 | The spec's hand-picked list |
| `extra` | 47 | Web search for the spec's `primary_to_find` list plus established coverage |
| `gdelt` | 6 | GDELT discovery, after the allowlist |

By tier, the 67 originals are 10 **primary** documents (DOJ, the Commerce–DOJ joint statement, Singapore's Ministry of Home Affairs and Police, the Prime Minister's Office, Nvidia's SEC filing, Malaysia's trade ministry), 23 **major** outlets, 23 **trade** outlets and 11 **other**.

### Discovery and allowlists

**GDELT** is a free index of world news. Its DOC 2.0 API returns article lists for a query. We asked five queries ("Megaspeed", "Speedmatrix", and so on) and got **471** URLs back. Only **6** survived the **allowlist** (a list of trusted domains: justice.gov, reuters.com, cnbc.com, straitstimes.com and others). That ratio is the point: discovery is cheap and noisy, and curation is the expensive part. A **blocklist** removes known content farms even if they would otherwise pass. In this run, search results kept surfacing AI-generated aggregators (explainx.ai, archyde.com, letsdatascience.com), and 22 such domains are now blocked.

### Politeness: robots.txt and rate limits

**robots.txt** is a file at a site's root saying which paths automated clients may fetch. We read it once per host and obey it: The Register disallows our path, so we skipped it. We also send at most one request per second per host, and on HTTP **429** ("too many requests") we back off and retry twice. A **403** ("forbidden") is respected, never worked around with a fake browser identity. Twelve sources returned 403.

### Cleaning: boilerplate removal

A news page is about 5% article and 95% navigation, ads, related links and scripts. Our Al Jazeera page was 209,953 bytes of HTML and 1,961 characters of article. **Boilerplate removal** is the job of separating the two. We use **trafilatura**, which scores blocks of the page by text density and link density and keeps the main content. PDFs (the Commerce–DOJ joint statement, Malaysia's MITI statement) go through **pypdf**, then a small heuristic re-joins lines broken mid-sentence into paragraphs.

### Canonical URLs

The same page can hide behind many URLs: `https://www.scmp.com/...` and `https://scmp.com/...?pgtype=topic`, or The Hill's `/amp/` version. A **canonical URL** is one normalised form: lower-case host, `www.` and `amp.` stripped, tracking parameters (`utm_*`, `fbclid`, `pgtype`...) removed, AMP suffixes removed, no fragment, no trailing slash. Two sources with the same canonical URL are one source. The seed list deliberately includes The Hill's `/amp/` URL to test this.

### Near-duplicates: shingles and Jaccard

Local TV sites in the US carry the same wire story under their own banner. Canonical URLs don't help, because the URLs differ. We compare text instead.

A **shingle** is a run of k consecutive words. With k = 5, "the U.S. Department of Justice charged three people" yields "the u s department of", "u s department of justice", "s department of justice charged", and so on. Turn each article into its set of shingles. The **Jaccard similarity** of two sets is the size of their intersection divided by the size of their union:

J(A, B) = |A ∩ B| / |A ∪ B|

Identical texts score 1. Texts that share a long quote but add their own reporting score in between. Five-word shingles are strict enough that unrelated articles about the same event score near zero, because journalists rarely write the same five words in a row by accident.

The rule from the spec: two articles published within ±2 days of each other with J ≥ 0.6 are copies; the earliest is the original, and the copy gets `syndicated_from` pointing at it. Our real numbers:

| Copy | Original | J |
|---|---|---|
| KATV, CBS Austin, NBC Montana, Local 12, Turn to 10 | WJLA (Sinclair wire story, group A) | 1.00 |
| WBTV, Live 5 News, Atlanta News First | FOX5 Vegas (AP story, group B) | 1.00 |
| KOMO News, WJLA | KATU ("Top 5 moments", group C) | 1.00 |
| The Edge Malaysia | Singapore MHA statement | 0.94 |
| Singapore MHA clarification | Singapore Police clarification | 0.95 |

The two surprises are the last rows: The Edge Malaysia printed MHA's statement almost verbatim, and MHA republished the Police statement. Both are correct folds that we didn't plan for.

The highest Jaccard among the articles we kept separate tells you how much margin the threshold has: OC3D vs. the joint statement scored **0.487** (OC3D quotes most of it, then adds commentary), and Mothership vs. MHA **0.424**. The next pair down is 0.14. So 0.6 sits in a clear gap between "republished" (≥ 0.94) and "quotes heavily" (≤ 0.49).

Why keep copies at all, instead of deleting them? Because in Chapter 4, `n_sources` counts distinct outlets. Whether five stations counts as one source or five is a modelling choice: the spec says copies fold into one, so they count once, but we keep them so the UI can show "also carried by...".

### Chunking with offsets

LLMs and embedding models work best on passages, not whole articles. A **chunk** is a passage of roughly 250–400 tokens (a **token** is a word-piece; here we approximate it as one word or punctuation mark). Our chunker:

1. Splits the clean text into paragraphs (blocks separated by a blank line), remembering each paragraph's **character offsets** (start and end positions in the text).
2. Splits any paragraph over 400 tokens at sentence boundaries.
3. Greedily packs paragraphs until the chunk reaches 250 tokens, never exceeding 400.
4. Starts the next chunk with the previous chunk's last paragraph: **one paragraph of overlap**, so a fact split across a boundary is still whole in one chunk.

The chunk's text is always `clean_text[char_start:char_end]`. That invariant matters later: when extraction (Chapter 3) quotes a sentence, the UI can highlight exactly that span in the article.

Real distribution over 288 chunks: median 267 tokens, 10th percentile 132, 90th percentile 316, maximum 399. 61 chunks are under 250, mostly because whole articles are short (the SCMP teasers are under 1,000 characters) or because an article's last chunk takes whatever is left. The median article yields 3 chunks.

## How it's built

All of it lives in `yarn/ingest/`:

- **`sources.py`** loads `data/seed_sources.yaml` and canonicalises URLs. The AMP and tracking rules are three regexes and a query-string filter:

  ```python
  path = re.sub(r"/amp/?$", "/", path)
  path = re.sub(r"\.amp(\.html)?$", r"\1", path)
  path = re.sub(r"^/amp/", "/", path)
  query = [(k, v) for k, v in parse_qsl(parts.query) if not TRACKING_PARAMS.match(k)]
  ```

- **`fetch.py`**, `PoliteFetcher`: a robots.txt cache per host, a per-host clock (`_wait`), retry on 429 honouring `Retry-After` (capped at 30 s), and an on-disk cache under `data/raw/html/` keyed by a hash of the URL. Re-running `pin ingest` re-fetches only what failed.
- **`clean.py`**: trafilatura in precision mode first, then recall mode, then plain `html2txt` if a page comes back nearly empty. It also strips SEC EDGAR's SGML envelope and detects bot-challenge pages (see *What went wrong*).
- **`dedupe.py`**: `shingles()`, `jaccard()` and `fold_syndicated()`, which walks articles oldest-first and compares each one only against the originals seen so far, so a copy always points at an original, never at another copy.
- **`chunk.py`**: `paragraph_spans()` finds paragraphs with a regex and keeps their offsets; `chunk_text()` packs them as described above.
- **`discover.py`**: GDELT with a 6-second gap between calls (GDELT asks for at most one every 5 s) and a 24-hour cache of results.
- **`pipeline.py`** wires it together and writes `data/processed/articles.jsonl`, `chunks.jsonl`, `syndication.jsonl` and `fetch_failures.jsonl`. Clean text goes to `data/raw/text/<article_id>.txt`. Article ids are `a_` plus 12 hex characters of the SHA-1 of the canonical URL, so they are stable across runs.

## Design decisions

| Decision | Rejected | Why |
|---|---|---|
| Add 57 web-searched sources to the seed list | GDELT only | GDELT returned 6 usable URLs; the spec needs 60+ articles and its primary documents |
| Block content farms by domain | Allowlist only | §5 requires skipping them; the list makes it auditable |
| Respect 403s and bot challenges | Spoof a browser | Politeness rule §2.5; the primary content was available elsewhere (justice.gov/opa) |
| Approximate tokens by regex | tiktoken / Anthropic token counting | Chunk sizing only needs to be roughly right; no dependency, deterministic |
| Chunk originals only | Chunk copies too | Copies would fill result lists with duplicates and double extraction cost |
| Keep copies as articles | Delete them | The UI and `n_sources` need to know who carried a story |
| pypdf for PDFs | pdfminer, PyMuPDF | Pure Python and enough for text-only government PDFs |

## What went wrong

- **GDELT said "please slow down" on the very first call.** Its rate-limit reply is plain text with HTTP 200, not a 429, so code that trusts status codes would crash parsing it as JSON. The fix checks that the body starts with `{`, backs off 6 s, then 12 s, then 18 s, and caches the day's results so reruns never hit GDELT again.
- **Three primary documents came back with zero characters.** Two were justice.gov US Attorney pages that serve an Akamai bot challenge (a tiny HTML page with `<meta http-equiv="refresh" ... bm-verify=...>`) instead of the release. We don't bypass bot detection, so these are now detected and logged as "bot challenge (not bypassed)". The same releases exist on the DOJ Office of Public Affairs site, which we ingested. The third was Nvidia's 8-K exhibit on sec.gov: EDGAR wraps HTML in an SGML `<DOCUMENT><TEXT>` envelope that confused trafilatura. Stripping the envelope fixed it, and its title, the literal word "Document", is now replaced by a better one.
- **The Commerce–DOJ joint statement was 403 at commerce.gov**, but the same PDF is served by justice.gov. Searching for a second copy of a primary document is often faster than fighting the first.
- **My own patch silently didn't apply.** I edited `clean.py` by string replacement after ruff had reformatted the function, so the old text no longer matched and the edit was a no-op. The next run crashed on an import. Lesson: replacement-based edits must assert that they matched.
- **SCMP pages are teasers.** Two SCMP articles cleaned to 913 and 967 characters: the rest is behind a soft paywall rendered client-side. They pass the 600-character minimum and are kept, but they will contribute little.
- **A self-signed certificate** on one site (PC Gamer) failed TLS verification from this network. We don't disable verification; it's listed as an open gap.

Final failure tally (18): 12 × HTTP 403, 2 × bot challenge, 1 × 429 (VentureBeat, after retries), 1 × 404, 1 × robots.txt, 1 × TLS.

## Try it

```bash
uv run pin ingest --discover
```

prints one line per source and then:

```
             sources: 97
  articles_with_text: 79
           originals: 67
   syndicated_copies: 12
  paywalled_metadata: 3
            failures: 18
              chunks: 288
     failure_reasons: {'HTTP 429': 1, 'HTTP 403': 12, 'bot challenge': 2, 'HTTP 404': 1, 'robots.txt disallows': 1, 'ConnectError: [SSL: ...]': 1}
             by_tier: {'major': 23, 'trade': 23, 'primary': 10, 'other': 11}
```

A second run takes seconds: fetches and GDELT results are cached. The acceptance tests:

```bash
uv run pytest tests/test_ingest.py -q    # 20 passed, including:
# test_corpus_has_60_articles, test_syndication_groups_fold_into_one[A and B],
# test_every_chunk_maps_back_to_its_text
```

![Where the corpus ends up: the reader shows an article's clean text, with the sentence behind a claim highlighted (Chapter 6)](../img/reader-quote-drawer.png)

## The running question

*"What links the Super Micro indictment to Alice Huang?"*

We can't search yet, but we can ask whether the corpus can answer it at all. Of 288 chunks, **7** mention both "Super Micro" and "Alice Huang", and **164** mention Megaspeed, the company that actually connects them. So the answer is in the corpus, spread across several articles. That is exactly the setting where keyword search alone will struggle (Chapter 2) and a graph will help (Chapter 4).

## Interview drill

1. **Why canonicalise URLs before fetching?** *To avoid fetching and storing the same page twice under tracking or AMP variants. It's cheap, exact and runs before any network call.*
2. **Why 5-word shingles and Jaccard rather than comparing whole texts?** *Wire copies differ in headers, bylines and boilerplate, so exact hashes fail. Shingles turn text into a set where shared runs of words count, and Jaccard is a bounded, interpretable overlap. In our corpus, copies scored ≥ 0.94 and the closest non-copy 0.49.*
3. **What's the risk of a too-low Jaccard threshold?** *Folding an article that quotes a press release heavily but adds new facts, losing that reporting. OC3D at 0.49 against the joint statement is the real example.*
4. **Why keep character offsets on chunks?** *So every extracted quote can be verified as an exact substring and highlighted in its source. Provenance is a hard requirement in risk intelligence.*
5. **What breaks first at 100 times the data?** *Shingle comparison is O(n²) per day-window. At 8,000 articles it's fine, but at news-firehose scale you'd switch to MinHash with locality-sensitive hashing. The single-threaded polite fetcher becomes the bottleneck too; you'd run per-host queues in parallel. And curation by hand (the `extra_sources` list) stops scaling, so you need a source-quality model.*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Corpus | The fixed set of documents a system searches | 01 |
| GDELT | A free global news index with a document search API | 01 |
| Allowlist / blocklist | Domains explicitly trusted / explicitly rejected | 01 |
| robots.txt | A site's rules for automated clients | 01 |
| HTTP 403 / 429 | "Forbidden" / "too many requests" | 01 |
| Boilerplate removal | Separating a page's main text from navigation and ads | 01 |
| trafilatura | Python library for boilerplate removal and metadata | 01 |
| Canonical URL | One normalised form of a URL | 01 |
| Syndication | One story republished by several outlets | 01 |
| Shingle | A run of k consecutive words | 01 |
| Jaccard similarity | Intersection over union of two sets | 01 |
| Chunk | A passage of roughly 250–400 tokens, the unit of retrieval and extraction | 01 |
| Token | A word-piece; approximated here as one word or punctuation mark | 01 |
| Character offsets | Start and end positions of a span within a text | 01 |
| Primary document | A first-hand source: government release, court filing, company filing | 01 |
