"""Three-sentence article summaries for the headline rail (EXTRACT_MODEL), cached by text hash."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

from yarn import llm
from yarn.config import CACHE, settings
from yarn.ingest.pipeline import ARTICLES, TEXT_DIR, read_jsonl, write_jsonl

CACHE_DIR = CACHE / "summaries"
MAX_CHARS = 24000
SYSTEM = (
    "You summarise news articles and official documents for an analyst's reading list. "
    "Write exactly three plain sentences, at most 80 words in total. Keep attribution "
    '("prosecutors allege", "the company denies"): never state an allegation as fact. '
    "Cover only the export-control and intelligence story; leave out personal-life details. "
    "Reply with the summary only."
)


def _key(text: str) -> str:
    return hashlib.sha256(json.dumps([SYSTEM, settings.extract_model, text]).encode()).hexdigest()[:24]


def summarise_one(article: dict) -> tuple[str | None, bool]:
    path = TEXT_DIR / f"{article['id']}.txt"
    if not path.exists():
        return None, True
    text = path.read_text()[:MAX_CHARS]
    cpath = CACHE_DIR / f"{_key(text)}.json"
    if cpath.exists():
        return json.loads(cpath.read_text())["summary"], True
    msg = llm.create(
        "phase3",
        "summary",
        model=settings.extract_model,
        max_tokens=1000,
        output_config={"effort": "low"},
        system=SYSTEM,
        messages=[{"role": "user", "content": f"{article['outlet']}: {article['title']}\n\n{text}"}],
    )
    summary = " ".join(b.text for b in msg.content if b.type == "text").strip()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cpath.write_text(json.dumps({"article_id": article["id"], "summary": summary}))
    return summary, False


def summarise(workers: int = 8) -> dict:
    articles = read_jsonl(ARTICLES)
    todo = [a for a in articles if not a.get("syndicated_from") and not a.get("paywalled")]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = dict(zip([a["id"] for a in todo], ex.map(summarise_one, todo), strict=True))
    for a in articles:
        if a["id"] in results:
            a["summary"] = results[a["id"]][0]
    write_jsonl(ARTICLES, articles)
    return {
        "summarised": sum(1 for s, _ in results.values() if s),
        "calls_made": sum(1 for _, cached in results.values() if not cached),
    }
