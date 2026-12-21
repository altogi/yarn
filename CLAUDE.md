# Project Yarn

Spec: PROJECT_YARN.md. Progress: PROGRESS.md. Resume from the first unfinished phase.

## Commands (filled in as they come to exist)

- Install: `uv sync`
- Tests: `uv run pytest`
- Lint: `uv run ruff check . && uv run ruff format --check .`
- Neo4j: `docker compose up -d neo4j`
- CLI: `uv run pin --help`; corpus `uv run pin ingest --discover`; load `uv run pin load`; search `uv run pin search "q" --mode bm25`; extract `uv run pin extract [--limit N]`; resolve `uv run pin resolve` (then `pin load`); eval `uv run pin eval [--no-judge] [--no-sweeps]`; labels `uv run pin label [qid]`
- API + UI: `uv run uvicorn yarn.api.app:app --port 8000` (serves web/dist); web: `cd web && npm run build | npm run dev | npx playwright test`
- Ask: `POST /ask {question, as_of}`; answer eval `uv run python -c "from yarn.evaluation.answers import run_answers as r; print(r()['summary'])"` (cached); book screenshots `cd web && BOOK=1 npx playwright test e2e/book.spec.ts`
- Investigate: `POST /investigate {task}` (SSE); agent eval `uv run python -c "from yarn.evaluation.agent import run_agent_eval as r; print(r()['summary'])"` (about $1)
- Demo/CI: `docker compose up --build` (demo corpus); `YARN_DATA=demo uv run pin load && YARN_DATA=demo uv run python scripts/ci_eval.py [--write]`; rebuild demo `uv run python scripts/build_demo.py`
- Static site (GitHub Pages, no LLM online): `uv run python scripts/build_site.py` -> `site/`; `--record` re-records the agent runs
- Evaluation page: `GET /eval` (built by `yarn/evaluation/report.py` from the newest files in eval/results); UI at `/#evaluation`
- Communities: `uv run pin communities`; global ask `POST /ask {question, scope: "global"}`
- Reports: `uv run python scripts/phase2_report.py`, `scripts/phase3_report.py`, `scripts/phase4_report.py`, board check `scripts/check_board.py`, `scripts/phase5_report.py <results.json>`; glossary `uv run python scripts/sync_glossary.py`

## Rules (PROJECT_YARN.md §2)

- Build phases in order (§15) autonomously. Decide sensible defaults; log each in docs/DECISIONS.md (date, phase, decision, alternatives, why).
- Stop and ask only for a missing prerequisite you can't fix, or a destructive action outside this repo.
- Failed acceptance check: fix it; if impossible after a serious attempt, log under "Open gaps" in PROGRESS.md and continue.
- Phase routine: re-read spec + previous chapter -> build -> tests green -> acceptance check (keep real output) -> chapter -> update README/PROGRESS/DECISIONS -> commit `phase N: <title>`.
- One book chapter per phase in docs/book/NN-<slug>.md with the 9 sections of §2.3; extend the glossary in 00-overview.md.
- Python 3.12, uv, ruff, pytest; TypeScript frontend. No RAG/agent frameworks (no LangChain, LlamaIndex): Anthropic SDK, neo4j driver, plain Python.
- Only §6 dependencies; log any addition in DECISIONS.md.
- Secrets in `.env` (gitignored); commit `.env.example`. Never print or commit keys.
- Follow §5 scope and sourcing rules without exception. No photos of real people.
- §4 case facts are test fixtures and search seeds only; never write them into the graph. The graph is built only by the pipeline.
- Spec wrong or outdated: fix sensibly, log in DECISIONS.md, update PROJECT_YARN.md.
- Cost: cache the extraction system prompt; cache extraction results by chunk hash; track LLM calls/tokens per phase.
- Politeness: no paywalled fetches; respect robots.txt; max 1 request/second/host.
- The CLI is `pin`, not `yarn`.
