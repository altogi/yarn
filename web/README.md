# Project Yarn · web

React + Vite + TypeScript + Cytoscape pinboard (see `docs/book/06-pinboard.md`).

- `npm run build` writes `dist/`, which FastAPI serves at `/` (`uv run uvicorn yarn.api.app:app`).
- `npm run dev` serves on :5173 and proxies `/api` to :8000.
- `npx playwright test` runs the smoke test (starts the API on `YARN_PORT`, default 8077, if needed).
