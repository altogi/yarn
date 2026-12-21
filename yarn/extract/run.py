"""`pin extract`: one LLM call per chunk, verified, cached on disk by chunk hash."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from yarn import llm
from yarn.config import CACHE, PROCESSED, settings
from yarn.extract.prompt import system_prompt, user_message
from yarn.extract.schema import TOOL
from yarn.extract.verify import verify_claim
from yarn.ingest.pipeline import ARTICLES, CHUNKS, read_jsonl, write_jsonl

CACHE_DIR = CACHE / "extract"
EXTRACTIONS = PROCESSED / "extractions.jsonl"
REJECTED = PROCESSED / "rejected_claims.jsonl"
EFFORT = "medium"


def prompt_version() -> str:
    """Changes whenever the prompt, tool, model or effort change, so stale cache is never used."""
    blob = json.dumps([system_prompt(), TOOL, settings.extract_model, EFFORT], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def cache_key(chunk: dict, article: dict) -> str:
    blob = json.dumps(
        [
            prompt_version(),
            chunk["text"],
            article.get("outlet"),
            article.get("published_at"),
            article.get("title"),
        ]
    )
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def call_llm(chunk: dict, article: dict) -> dict:
    """One extraction call. Returns {"input": tool input or None, "stop_reason", "usage"}."""
    system = [{"type": "text", "text": system_prompt(), "cache_control": {"type": "ephemeral"}}]
    messages = [
        {
            "role": "user",
            "content": user_message(
                article["outlet"], article.get("published_at"), article.get("title"), chunk["text"]
            ),
        }
    ]
    for attempt in range(2):
        msg = llm.create(
            "phase3",
            "extract",
            model=settings.extract_model,
            max_tokens=8000,
            system=system,
            tools=[TOOL],
            tool_choice={"type": "auto"},
            output_config={"effort": EFFORT},
            messages=messages,
        )
        tool = next((b for b in msg.content if b.type == "tool_use"), None)
        if tool is not None:
            return {"input": tool.input, "stop_reason": msg.stop_reason, "attempts": attempt + 1}
        if msg.stop_reason == "refusal":
            return {"input": None, "stop_reason": "refusal", "attempts": attempt + 1}
        # No tool call: remind once, then give up on this chunk.
        messages = messages + [
            {
                "role": "assistant",
                "content": [b.model_dump() for b in msg.content if b.type in ("text", "thinking")] or "…",
            },
            {"role": "user", "content": "Please call the record_extraction tool now."},
        ]
    return {"input": None, "stop_reason": "no_tool_call", "attempts": 2}


def extract_chunk(chunk: dict, article: dict) -> tuple[dict, bool]:
    """Returns (raw result, from_cache)."""
    path = CACHE_DIR / f"{cache_key(chunk, article)}.json"
    if path.exists():
        return json.loads(path.read_text()), True
    res = call_llm(chunk, article)
    res["chunk_id"] = chunk["id"]
    res["prompt_version"] = prompt_version()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if res["input"] is not None:  # don't cache failures, so a rerun retries them
        path.write_text(json.dumps(res, ensure_ascii=False))
    return res, False


def verify_result(res: dict, chunk: dict, article: dict) -> tuple[dict, list[dict]]:
    tool_input = res.get("input") or {"entities": [], "claims": []}
    entities = {e["surface"]: e["type"] for e in tool_input.get("entities", [])}
    kept, rejected = [], []
    for c in tool_input.get("claims", []):
        ok, reason = verify_claim(c, entities, chunk["text"])
        if ok:
            # offsets relative to the article's clean text, for UI highlighting
            ok["article_char_start"] = chunk["char_start"] + ok["char_start"]
            ok["article_char_end"] = chunk["char_start"] + ok["char_end"]
            kept.append(ok)
        else:
            rejected.append({"chunk_id": chunk["id"], "reason": reason, "claim": c})
    return {
        "chunk_id": chunk["id"],
        "article_id": chunk["article_id"],
        "outlet": article["outlet"],
        "published_at": article.get("published_at"),
        "entities": tool_input.get("entities", []),
        "claims": kept,
        "stop_reason": res.get("stop_reason"),
    }, rejected


def extract(limit: int | None = None, workers: int = 8, log=print) -> dict:
    articles = {a["id"]: a for a in read_jsonl(ARTICLES)}
    chunks = read_jsonl(CHUNKS)
    if limit:
        chunks = chunks[:limit]
    results: dict[str, tuple[dict, bool]] = {}
    todo = []
    for c in chunks:  # cached first, so a rerun makes no calls at all
        p = CACHE_DIR / f"{cache_key(c, articles[c['article_id']])}.json"
        if p.exists():
            results[c["id"]] = (json.loads(p.read_text()), True)
        else:
            todo.append(c)
    log(f"{len(chunks)} chunks: {len(results)} cached, {len(todo)} to call ({settings.extract_model})")
    if todo:
        # One call first so the system prompt is in the cache before the parallel burst.
        first = todo[0]
        results[first["id"]] = extract_chunk(first, articles[first["article_id"]])
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(extract_chunk, c, articles[c["article_id"]]): c for c in todo[1:]}
            for n, f in enumerate(as_completed(futs), 2):
                c = futs[f]
                try:
                    results[c["id"]] = f.result()
                except Exception as e:  # keep going; failures are retried on the next run
                    results[c["id"]] = ({"input": None, "stop_reason": f"error: {e}"}, False)
                if n % 25 == 0:
                    log(f"  {n}/{len(todo)}")
    out, rejected = [], []
    for c in chunks:
        res, _ = results[c["id"]]
        row, rej = verify_result(res, c, articles[c["article_id"]])
        out.append(row)
        rejected += rej
    write_jsonl(EXTRACTIONS, out)
    write_jsonl(REJECTED, rejected)
    n_claims = sum(len(r["claims"]) for r in out) + len(rejected)
    return {
        "chunks": len(chunks),
        "calls_made": sum(1 for _, cached in results.values() if not cached),
        "from_cache": sum(1 for _, cached in results.values() if cached),
        "failed": Counter(r["stop_reason"] for r in out if r["stop_reason"] not in ("tool_use", "end_turn")),
        "entities": sum(len(r["entities"]) for r in out),
        "claims_proposed": n_claims,
        "claims_kept": n_claims - len(rejected),
        "rejected_by_reason": Counter(r["reason"] for r in rejected),
    }
