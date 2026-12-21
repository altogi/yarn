# Project Yarn: API + built UI in one image. Runs on the committed public-domain demo corpus by default
# (YARN_DATA=demo); mount data/ and set YARN_DATA=data to serve the full local corpus instead.

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never HF_HOME=/hf YARN_DATA=demo
# Dependencies first (cached layer): CPU-only torch on Linux, see pyproject [tool.uv.sources].
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY yarn ./yarn
COPY data/fixtures ./data/fixtures
COPY data/aliases_extra.yaml data/seed_sources.yaml ./data/
COPY demo ./demo
COPY --from=web /web/dist ./web/dist
RUN uv sync --frozen --no-dev
EXPOSE 8000
# Load the corpus into Neo4j (idempotent: ids are content hashes), then serve.
CMD ["sh", "-c", "uv run --no-sync pin load && exec uv run --no-sync uvicorn yarn.api.app:app --host 0.0.0.0 --port 8000"]
