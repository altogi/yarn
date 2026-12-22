# 09 · Shipping it

## Where we are

Eight chapters built a pipeline, a graph, three ways to search, a pinboard, cited answers and an agent. All of it ran on one laptop, against a corpus that exists only on that laptop. `data/` is gitignored because §5 keeps full article text local. So a fresh clone of the repository could do nothing at all: no corpus, no graph, nothing to show.

This chapter makes the project shippable:

- a **public-domain demo corpus** that can be committed;
- **one command** (`docker compose up`) that builds and runs everything from a fresh clone;
- a **CI pipeline** whose eval gate fails the build if retrieval quality drops;
- a plan for **Kubernetes on EKS**.

## What this chapter adds

```mermaid
flowchart LR
  subgraph Repo["committed"]
    D["demo/<br/>5 DOJ releases<br/>38 chunks · extractions · mentions"]:::new
    BL["eval/baseline.json<br/>nDCG@10 per config"]:::new
    GO["eval/gold.yaml + labels.jsonl"]
    DF[Dockerfile<br/>node build → python slim]:::new
    CI[".github/workflows/ci.yml"]:::new
  end
  DF --> IMG[image: API + UI + demo]:::new
  IMG --> C[docker compose up]:::new
  C --> NEO[(Neo4j)]
  C --> APP["pin load → uvicorn :8000"]:::new
  CI --> L[ruff · pytest]
  CI --> E[YARN_DATA=demo pin load<br/>→ scripts/ci_eval.py]:::new
  D --> E
  BL --> E
  GO --> E
  E -->|drop > 0.03| FAIL[build fails]:::new
  classDef new fill:#ffd7d7,stroke:#c00,stroke-width:2px
```

## Concepts

### A corpus you're allowed to commit

The spec asks for a "frozen fixture corpus" built from **public-domain US government documents only**. Under 17 U.S.C. §105, works of the US federal government have no copyright, so their full text can sit in a public repository. A news article from Fortune can't.

Of the 79 articles in the corpus, five qualify: the justice.gov releases.

| Date | Release |
|---|---|
| 2025-08-05 | Two Chinese nationals arrested for shipping AI chips to China (ALX Solutions) |
| 2025-12-08 | Authorities shut down a China-linked AI tech smuggling network |
| 2026-03-19 | Three charged with diverting AI technology to China (Liaw, Chang, Sun) |
| 2026-11-16 | Commerce-DOJ joint statement on Megaspeed |
| 2026-12-08 | Superseding indictment adds Shuwei Shao |

The Singapore ministry statements and the Malaysian trade ministry page are government documents too, but not *US* federal works, so they stay out. So does Nvidia's 8-K exhibit: it's filed with the SEC, but Nvidia wrote it.

`scripts/build_demo.py` copies, for those five articles only: the clean text, the chunks, the cached extractions (111 claims) and the entity mentions. It copies no claims, edges or indexes. Those are rebuilt by the pipeline itself:

```bash
YARN_DATA=demo uv run pin load
# neo4j: {'articles': 5, 'chunks': 38}
# vectors: {'embedded': 38, 'model': 'BAAI/bge-small-en-v1.5'}
# bm25: {'docs': 38, 'terms': 1170, 'avgdl': 158.4}
# graph: {'entities': 39, 'claims': 56, 'yarn': 39, 'supported_by': 94, 'disputed_by': 0}
```

No LLM call is needed: extraction and resolution are reused, and everything downstream is deterministic. The demo graph is a faithful sub-board. It shows the Super Micro case, Shao, Megaspeed and the joint statement. It doesn't show Alice Huang, because no US government document names her.

### One switch: `YARN_DATA`

Every path in the code comes from `yarn/config.py`. One environment variable chooses which corpus they point at:

```python
# YARN_DATA picks the corpus: data/ (the full, local-only corpus) by default, or demo/ (the committed
# public-domain corpus used by CI and `docker compose up`). Fixtures always come from data/fixtures.
DATA = (ROOT / os.getenv("YARN_DATA", "data")).resolve()
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
CACHE = DATA / "cache"
FIXTURES = ROOT / "data" / "fixtures"
```

CI, Docker and the clean-clone test use `YARN_DATA=demo`. Your laptop uses the default. Nothing else changes, which is the point: the demo runs the same code path as the real thing.

### An eval gate in CI

Unit tests check that functions do what they say. They don't check that search is still *good*. A tokenizer change that passes every test can still drop half the relevant passages from the top 10.

The eval gate runs the Chapter 5 evaluation on the demo corpus and compares it with a committed baseline:

```python
def run() -> dict:
    corpus = set(chunks_by_id())
    labels = {k: v for k, v in load_labels().items() if k[1] in corpus}  # gold labels for these chunks
    relevant = {qid for (qid, _), r in labels.items() if r["grade"] > 0}
    gold = [q for q in answerable(load_gold()) if q["id"] in relevant]  # questions this corpus can answer
    s = score(gold, CONFIGS, labels)
    return {"corpus": DATA.name, "questions": len(gold), "ndcg@10": {k: v["ndcg@10"] for k, v in s.items()}}
```

The labels are the same 2,829 graded labels from Chapter 5, restricted to the 38 demo chunks: 148 labels, 25 questions with at least one relevant demo chunk. (With the first 30 gold questions it was 81 labels and 12 questions. Doubling the gold set doubled the gate.) No new judging is needed and no LLM is called, so the gate is free and deterministic.

| Config | Baseline nDCG@10 (demo) | Full corpus (Ch. 5) |
|---|---|---|
| bm25 | 0.680 | 0.620 |
| dense | 0.689 | 0.630 |
| hybrid | 0.724 | 0.702 |
| hybrid_rerank | 0.694 | 0.699 |
| graph | 0.644 | 0.712 |

The ranking of configs differs from the full corpus. Hybrid is best here, the reranker costs 0.03 and graph mode costs another 0.05. That's expected. The demo corpus is five near-identical DOJ releases, so the reranker has little to separate, and a 39-thread graph boosts nearly every chunk, which only adds noise. **The demo gate guards against regressions. It doesn't measure quality.** Chapter 5's numbers stay the quality claim.

A build fails when any config drops more than **0.03** below baseline. Why 0.03? With 25 questions, one question's nDCG moving by 0.75 moves the mean by 0.03, and so do three questions moving by 0.25 each. That's a ranking visibly changing on more than one question. Smaller drops are plausible noise from library updates (a new torch changes float rounding, which can reorder near-ties). The check itself, with a deliberately raised baseline (output from the build, against the 12-question baseline of the time):

```text
config            baseline      now    delta
bm25                0.7186   0.7186  +0.0000 ok
dense               0.6471   0.6471  +0.0000 ok
hybrid              0.7121   0.7121  +0.0000 ok
hybrid_rerank       0.7422   0.7422  +0.0000 ok
graph               0.7542   0.7042  -0.0500 FAIL

nDCG@10 dropped more than 0.03 below baseline: graph
exit=1
```

### The image: two stages, CPU torch

The Dockerfile builds in two stages. A Node stage runs `npm ci && npm run build` and keeps only `web/dist`. A Python stage installs dependencies with uv from the lockfile, then copies the code, the demo corpus and the built UI. The start command loads the corpus and serves:

```dockerfile
CMD ["sh", "-c", "uv run --no-sync pin load && exec uv run --no-sync uvicorn yarn.api.app:app --host 0.0.0.0 --port 8000"]
```

`pin load` is idempotent: ids are content hashes and nodes are MERGEd, so restarting the container is safe.

One dependency detail decides whether the image carries several gigabytes it never uses. On Linux, PyPI's torch wheel pulls in CUDA. The lockfile listed 19 `nvidia-*`, `cuda-*` and `triton` packages. None of them is used: two small models run on CPU. The fix is two blocks in `pyproject.toml`, which point Linux at PyTorch's CPU index and leave macOS on PyPI:

```toml
[tool.uv.sources]
torch = [{ index = "pytorch-cpu", marker = "sys_platform == 'linux'" }]

[[tool.uv.index]]
name = "pytorch-cpu"
url = "https://download.pytorch.org/whl/cpu"
explicit = true
```

uv only honours a source for a *direct* dependency, so `torch` is now listed explicitly (it was already installed through sentence-transformers). The relock removed 239 lines and 19 packages. The final image is 734 MB of compressed layers (3.5 GB unpacked, most of it torch and the Python scientific stack).

### Tests that know where they are

Some tests carry real numbers: the expected board scores 19/20, Jensen Huang links to Sam Shao in graph mode. They're only true on the full corpus. A shared fixture makes that explicit:

```python
FULL_CORPUS = DATA == (ROOT / "data").resolve() and (PROCESSED / "chunks.jsonl").exists()


@pytest.fixture(scope="session")
def neo4j_up(full_corpus):  # every Neo4j test is a full-corpus test
    ...
```

On the laptop at the time of the build: 69 passed (73 today). In a clean clone or CI: 50 passed and 19 skipped. The demo corpus gets its own check, the eval gate, rather than full-corpus assertions it can't meet.

## How it's built

| File | What |
|---|---|
| `yarn/config.py` | `YARN_DATA` switch |
| `scripts/build_demo.py` | Builds `demo/` from `data/`, public-domain hosts only, with its own `.gitignore` for rebuilt outputs |
| `demo/` | 5 texts, 38 chunks, extractions, mentions, 39 entities (230 KB) |
| `scripts/ci_eval.py` | Eval gate: `--write` sets the baseline, the default compares (exit 1 on regression) |
| `eval/baseline.json` | Demo-corpus nDCG@10 per config, tolerance 0.03 |
| `Dockerfile`, `.dockerignore` | Two-stage build; `data/raw`, `data/processed`, `.env` and `docs/` never enter the image |
| `docker-compose.yml` | `neo4j` + `app`; ports, password and corpus overridable from the environment |
| `.github/workflows/ci.yml` | Lint, tests, demo load, eval gate, web lint and build |
| `tests/conftest.py` | `full_corpus` and `neo4j_up` fixtures |

## Design decisions

- **Commit derived inputs, not derived outputs.** `demo/` holds extractions and mentions, the expensive LLM work. Claims, YARN edges, BM25 and embeddings are rebuilt by `pin load` in CI, so CI exercises the graph builder, not a snapshot of its output.
- **Gate on the demo corpus, report on the full one.** CI can't see the full corpus. The gate catches regressions. Quality numbers come from local runs and are committed in `eval/results/`.
- **Every config is gated, not just the best.** A change to RRF could help graph mode and quietly break hybrid. Five numbers cost nothing extra.
- **Load at container start, not at build time.** Neo4j isn't running during `docker build`. On EKS this becomes a separate `Job` (see the README).
- **Defaults that work without `.env`.** Compose now falls back to a local-only Neo4j password, so `docker compose up` in a fresh clone needs no setup. The real key and password still come from `.env`, which is gitignored.
- **No push.** The repository has no remote, so the workflow hasn't run on GitHub. Every step was run locally, against the same commands and a fresh Neo4j container (below).

## What went wrong

- **The first demo eval crashed on a missing alias file.** `YARN_DATA=demo` moved *every* path under `demo/`, including `aliases_extra.yaml` (three general-knowledge aliases) and `seed_sources.yaml`. Those are hand-written configuration, not corpus. Code now reads them from `data/` whatever `YARN_DATA` says, like the fixtures.
- **Full-corpus tests ran against the demo.** With a demo-loaded Neo4j reachable, three tests ran and failed: the expected board, BM25 parameters and graph paths. Their skip conditions checked "is Neo4j up?" rather than "is this the corpus the assertion is about?" Fix: the `full_corpus` fixture.
- **"Not Found" from the demo.** The container served the graph fine inside (`curl` in the container worked), but port 8090 on the host returned a bare `Not Found`. That port belonged to another program on the machine. Compose ports are now overridable (`YARN_PORT`), and the test used 18090.
- **The reranker download on first search** took 55 s in a fresh container. It's documented in the README, and baked into the image in the EKS plan.

## Try it

```bash
docker compose up --build          # fresh clone: http://localhost:8000 (YARN_PORT=… to change)

# the CI steps, locally, against a throwaway Neo4j on other ports
docker run -d --name yarn-ci-neo4j -p 17687:7687 -e NEO4J_AUTH=neo4j/ci-password-local neo4j:5-community
export YARN_DATA=demo NEO4J_URI=bolt://localhost:17687 NEO4J_PASSWORD=ci-password-local
uv run pin load && uv run python scripts/ci_eval.py
docker rm -f yarn-ci-neo4j

uv run python scripts/build_demo.py   # after a pipeline change: rebuild demo/, then ci_eval.py --write
```

The clean-clone run, from a copy of exactly the files git would ship:

```text
$ docker compose -p yarnclean up --build -d
 Container yarnclean-neo4j-1 Healthy
 Container yarnclean-app-1 Started
$ docker logs yarnclean-app-1
neo4j: {'articles': 5, 'chunks': 38}
vectors: {'embedded': 38, 'model': 'BAAI/bge-small-en-v1.5'}
graph: {'entities': 39, 'claims': 56, 'yarn': 39, 'supported_by': 94, ...}
INFO:     Uvicorn running on http://0.0.0.0:8000
$ curl -s 127.0.0.1:18090/graph | jq '.nodes | length'      # 30 nodes, 39 edges
$ curl -s '127.0.0.1:18090/search?q=Megaspeed%20joint%20statement&mode=graph&k=3'
  a_055b181e6b06_c000 (the joint statement), a_c2ed59a526e7_c007, a_c2ed59a526e7_c002
```

In the browser, clicking the superseding-indictment headline lights its claims, as on the full board.

## The running question

*What links the Super Micro indictment to Alice Huang?* On the demo board: nothing, and that's the right answer for that corpus. The five DOJ releases connect the indictment to Megaspeed: Shao `ACTED_FOR` Megaspeed (charged), and the joint statement describes the investigation of Megaspeed. None of them mentions Alice Huang. The link from Megaspeed to her comes only from news reporting and Singapore government statements, which can't be committed.

A shipped product has to be honest about the same thing. The demo shows what the public record alone supports. The full board shows what reporting adds, labelled with weaker statuses.

## Interview drill

1. **How do you put an LLM-built system under CI without paying for LLM calls on every push?** *Split by cost. Commit the expensive, slow-changing outputs (extractions keyed by chunk hash, relevance labels) and rebuild everything deterministic downstream in CI. The gate here makes zero LLM calls. LLM-judged evals (answers, agent tasks) run on demand or nightly, sampled, with their results committed.*
2. **Your eval gate has 25 questions. How do you pick the threshold?** *From the granularity and the noise. One question's nDCG moving by about 0.75 shifts the mean by 0.03. Below that, library updates and float near-ties can move scores without a real change. Use a larger gold set or bootstrap intervals for a tighter gate. And gate every config, so a change that helps one and hurts another gets caught.*
3. **Why not commit the full corpus to make CI realistic?** *Copyright (§5): news articles can't be redistributed. US federal works are public domain (17 U.S.C. §105), so the five DOJ releases can be. The cost is that the demo corpus behaves differently (BM25 beats dense on it), so it guards against regressions but doesn't measure quality.*
4. **What changes when you move compose to EKS?** *State and startup. Neo4j becomes a single-replica StatefulSet with a PVC, or AuraDB. Loading moves from container start into a Job. Models get baked in or served from EFS. Secrets come from Secrets Manager via External Secrets. The ALB idle timeout must cover the 3-minute SSE stream. The app itself is stateless and scales horizontally.*
5. **What breaks first at 100 times the data?** *`pin load` at container start: re-embedding and re-MERGEing 30,000 chunks on every pod restart. It has to become a versioned, incremental Job keyed by content hash. Next is the in-memory `Store`, which holds every claim, chunk and article per pod: at 100× that's gigabytes per replica. It would move to Neo4j queries with a small cache, or a read replica. Then the CI demo corpus stops being representative, so add a sampled nightly eval on a larger private corpus.*

## Glossary additions

| Term | Meaning | First used |
|---|---|---|
| Demo corpus | The committed, public-domain slice of the corpus (`demo/`) used by CI and Docker | 09 |
| Eval gate | A CI step that fails the build when a quality metric drops below a committed baseline | 09 |
| Baseline | Committed metric values a gate compares against (`eval/baseline.json`) | 09 |
| Public domain (US federal works) | Works of the US federal government have no copyright (17 U.S.C. §105) | 09 |
| Multi-stage build | A Dockerfile whose early stages build artefacts that only the last stage keeps | 09 |
| Clean-clone test | Running the project from only the files git would ship, to catch hidden local state | 09 |
