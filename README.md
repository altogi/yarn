# Project Yarn

A local web app that reads a news story as an investigator's board: the people, companies, agencies and court cases in it, joined by threads, where every thread is a sourced, status-aware claim. The case is the alleged diversion of Nvidia chips to China via Megaspeed, the related Super Micro criminal case, and the Alice Huang intelligence allegations.

The full spec is [PROJECT_YARN.md](PROJECT_YARN.md); progress is in [PROGRESS.md](PROGRESS.md); the book explaining every part is in [docs/book](docs/book/00-overview.md).

## Try it in one command

```bash
git clone <this repo> && cd yarn
docker compose up --build        # then open http://localhost:8000
```

This builds the API and UI, starts Neo4j, loads the **demo corpus** and serves the pinboard. The demo corpus is the five public-domain US Department of Justice releases from the full corpus (`demo/`, about 230 KB: 38 chunks, 39 entities, 39 threads). No API key is needed for the board, the reader, the timeline or search. Ask and Investigate also need `ANTHROPIC_API_KEY` in `.env`. The first graph-mode search downloads the reranker (about 1 GB) into a volume.

The full corpus (79 articles, 109 threads) is built locally by the pipeline and never committed (§5: full text stays local).

## Full pipeline

```bash
cp .env.example .env        # then add ANTHROPIC_API_KEY and a NEO4J_PASSWORD
uv sync
docker compose up -d neo4j
uv run pin health
uv run pin ingest --discover   # fetch, clean, dedupe, chunk (Phase 1)
uv run pin extract             # LLM claims + summaries (~$2.4 first run; reruns are free)
uv run pin resolve             # entity resolution (aliases, fuzzy, cached LLM adjudication)
uv run pin load                # Neo4j: articles, chunks, vectors, entities, claims, YARN edges; BM25
uv run pin communities         # Leiden communities + cited summaries (7 calls, cached)
uv run python scripts/check_board.py   # 19/20 of the expected board
uv run pin search "How is Jensen Huang connected to Sam Shao?" --mode graph --debug
uv run pin eval --no-judge     # retrieval metrics from the committed labels
uv run pytest
(cd web && npm install && npm run build)
uv run uvicorn yarn.api.app:app --port 8000   # open http://localhost:8000
```

## Architecture

```mermaid
flowchart LR
  subgraph Build["Build (offline, cached)"]
    S[seed list + GDELT] --> I[ingest:<br/>fetch · clean · dedupe · chunk]
    I --> X[extract:<br/>Sonnet, strict tool,<br/>verified quotes]
    X --> R[resolve:<br/>alias · fuzzy · LLM]
    R --> L[load]
  end
  L --> N[(Neo4j<br/>Article · Chunk · Entity · Claim<br/>YARN edges · vector + full-text)]
  L --> B[BM25 indexes]
  subgraph Serve["Serve (FastAPI)"]
    Q[search:<br/>BM25 + dense → RRF →<br/>rerank → graph boost]
    A[ask:<br/>chunks + claim lines →<br/>cited answer]
    G[investigate:<br/>tool loop + verifier, SSE]
    T["graph(as_of):<br/>status derived per date"]
  end
  N --> Q & A & G & T
  B --> Q
  Q --> A --> G
  Serve --> UI[React + Cytoscape pinboard:<br/>rail · board · drawer · timeline]
```

| Layer | Code | Book |
|---|---|---|
| Corpus | `yarn/ingest/` | [01](docs/book/01-corpus.md) |
| Lexical search | `yarn/retrieval/bm25.py` | [02](docs/book/02-bm25.md) |
| Claim extraction | `yarn/extract/` | [03](docs/book/03-extraction.md) |
| Entity resolution and claim graph | `yarn/resolve/`, `yarn/graph/` | [04](docs/book/04-graph.md) |
| Hybrid and graph retrieval, eval | `yarn/retrieval/`, `yarn/evaluation/` | [05](docs/book/05-hybrid-and-eval.md) |
| API and pinboard | `yarn/api/`, `web/` | [06](docs/book/06-pinboard.md) |
| Cited answers | `yarn/answer/` | [07](docs/book/07-asking-the-graph.md) |
| Investigator agent | `yarn/agent/` | [08](docs/book/08-investigator.md) |
| CI, Docker, deployment | `.github/`, `Dockerfile`, `demo/` | [09](docs/book/09-shipping.md) |
| Communities and global Ask | `yarn/graph/communities.py`, `yarn/answer/global_ask.py` | [10](docs/book/10-graphrag-stretch.md) |

![The pinboard](docs/img/pinboard-dec8.png)

![Evidence for one thread](docs/img/edge-evidence.png)

## Retrieval results

> The tables below are the first evaluation (82 articles, 30 gold questions), as written up in the book. The current numbers, on 164 headlines and 60 gold questions, are on the app's Evaluation page (`/#evaluation`): full-stack nDCG@10 0.71 over 52 answerable questions, 44 of 52 answers correct, 8 of 8 unanswerable questions declined.

26 answerable gold questions, 1,085 pooled relevance labels graded by claude-opus-5-5 ([Chapter 5](docs/book/05-hybrid-and-eval.md)):

| config | Recall@10 | MRR | nDCG@10 | p50 ms |
|---|---|---|---|---|
| bm25 | 0.551 | 0.809 | 0.689 | 0.1 |
| dense | 0.559 | 0.819 | 0.723 | 15 |
| hybrid (RRF) | 0.644 | 0.764 | 0.762 | 18 |
| hybrid_rerank | 0.682 | 0.873 | 0.789 | 1,159 |
| graph | 0.697 | 0.879 | 0.800 | 1,193 |

## Answer results

Ask mode on all 30 gold questions, judged sentence by sentence by claude-sonnet-5-5 ([Chapter 7](docs/book/07-asking-the-graph.md)):

| Citation precision | Coverage | Abstention (unanswerable) | Status language kept | Answerable: correct / partial / incorrect |
|---|---|---|---|---|
| 0.880 (0.87–0.92 across runs) | 0.65 | 4/4 | 29/30 | 22 / 4 / 0 |

![Ask mode](docs/img/ask-q13.png)

## Investigator results

An agent that plans, calls read-only tools, tests a hypothesis against denials, and has its brief verified sentence by sentence ([Chapter 8](docs/book/08-investigator.md)). Five §13 tasks, judged against checklists:

| Tasks succeeded | Checklist coverage | Status language | In budget | Tool calls / task | Seconds / task | Cost (5 tasks) |
|---|---|---|---|---|---|---|
| 3/5 | 0.84 | 5/5 | 5/5 | 5 | 58 | $1.03 |

![Investigate mode](docs/img/investigate-trace.png)

## Global questions

Leiden communities over the YARN edges, one cited summary each, and map-reduce answers for story-wide questions ([Chapter 10](docs/book/10-graphrag-stretch.md)). Eleven communities (modularity 0.54), and the three largest are the story's three threads. "What are the main threads in this story?" gets a 25-claim cited answer covering all three plus the separate DOJ cases. Local Ask on the same question missed the Super Micro case.

![Global mode](docs/img/global-threads.png)

## CI

`.github/workflows/ci.yml` runs on every push:

- ruff, format check and pytest. Tests that need the full local corpus skip.
- It loads the demo corpus into a Neo4j service container and runs `scripts/ci_eval.py`, which fails if any retrieval config's nDCG@10 on the demo corpus drops more than 0.03 below `eval/baseline.json`.
- Web lint and build.

Demo-corpus baseline (12 questions, 81 labels): bm25 0.719, dense 0.647, hybrid 0.712, hybrid_rerank 0.742, graph 0.704.

## Moving to Kubernetes (EKS)

Compose runs two services: Neo4j and the app. On EKS:

- **Neo4j** → a `StatefulSet` with one replica and a `gp3` PersistentVolumeClaim, or the official Neo4j Helm chart, or a managed AuraDB (then delete the StatefulSet). Community edition has no clustering, so it stays one replica. Back it up with EBS snapshots of the PVC, or `neo4j-admin database dump` in a `CronJob` to S3.
- **App** → a `Deployment` (2+ replicas behind a `Service` and an ALB `Ingress` from the AWS Load Balancer Controller). The image is the same Dockerfile, pushed to ECR. Requests are stateless apart from in-process caches, so replicas scale horizontally. Give each pod about 3 GiB of memory for the two local models.
- **Loading** → move `pin load` out of the container's start command into a Kubernetes `Job` (or an init container on a single "loader" Deployment). Run it once per corpus version, so replicas don't all reload Neo4j on start.
- **Models** → bake the bge models into the image (`HF_HOME` populated at build time) or mount them from an EFS volume. Don't let every pod download 1 GB at start.
- **Secrets** → `ANTHROPIC_API_KEY` and the Neo4j password in AWS Secrets Manager, synced by the External Secrets Operator into a Kubernetes `Secret` and exposed as env vars. Use IRSA for any AWS API access. No keys in the image or the manifest.
- **The full corpus** → raw text stays out of the image (copyright). Put `data/` on S3 with restricted access, and have the loader `Job` pull it. Set `YARN_DATA` to its mount path.
- **Long requests** → `/investigate` streams for up to about 3 minutes. Raise the ALB idle timeout to at least 300 s and turn off proxy buffering for `text/event-stream`.
- **Observability** → the app already logs LLM calls with tokens and seconds. Ship them to CloudWatch, alarm on spend per hour, and use `/health` (it pings Neo4j) as the readiness probe.

## Status

See [PROGRESS.md](PROGRESS.md).

## Public snapshot (GitHub Pages)

`uv run python scripts/build_site.py` writes `site/`: the web app plus every response it needs as JSON, with keyword, semantic and hybrid search running in the browser and recorded examples for Ask, Global and Investigate. It has no server and makes no LLM calls, so it can be shared freely. Article full text is not included, except US government documents.

