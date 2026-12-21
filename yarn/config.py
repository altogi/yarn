"""Settings read from the environment (and .env). Never log secret values."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# YARN_DATA picks the corpus: data/ (the full, local-only corpus) by default, or demo/ (the committed
# public-domain corpus used by CI and `docker compose up`). Fixtures always come from data/fixtures.
DATA = (ROOT / os.getenv("YARN_DATA", "data")).resolve()
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
CACHE = DATA / "cache"
FIXTURES = ROOT / "data" / "fixtures"


@dataclass(frozen=True)
class Settings:
    extract_model: str = os.getenv("EXTRACT_MODEL", "claude-sonnet-5-5")
    reason_model: str = os.getenv("REASON_MODEL", "claude-sonnet-5-5")
    neo4j_uri: str = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    neo4j_user: str = os.getenv("NEO4J_USER", "neo4j")
    neo4j_password: str = os.getenv("NEO4J_PASSWORD", "")
    embed_model: str = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
    rerank_model: str = os.getenv("RERANK_MODEL", "BAAI/bge-reranker-base")

    @property
    def has_anthropic_key(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY"))


settings = Settings()
