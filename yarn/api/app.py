"""FastAPI app (PROJECT_YARN.md §10). Run: uv run uvicorn yarn.api.app:app --reload"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from yarn.api.store import store
from yarn.config import ROOT, settings
from yarn.extract.schema import STATUSES

app = FastAPI(title="Project Yarn", version="0.1")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
api = APIRouter()
MODES = ["bm25", "bm25_stem", "fulltext", "dense", "hybrid", "hybrid_rerank", "graph"]


@api.get("/health")
def health() -> dict:
    from yarn.graph.db import driver, ping

    out = {"neo4j": ping(), "embed_model": settings.embed_model, "rerank_model": settings.rerank_model}
    if out["neo4j"]:
        with driver().session() as s:
            out["indexes"] = {r["name"]: r["state"] for r in s.run("SHOW INDEXES YIELD name, state")}
            out["chunks_with_embedding"] = s.run(
                "MATCH (c:Chunk) WHERE c.embedding IS NOT NULL RETURN count(c) AS n"
            ).single()["n"]
    st = store()
    out["counts"] = {"articles": len(st.articles), "entities": len(st.entities), "claims": len(st.claims)}
    return out


@api.get("/articles")
def articles(
    date_from: str | None = Query(None, alias="from"), date_to: str | None = Query(None, alias="to")
):
    return store().article_list(date_from, date_to)


@api.get("/articles/{aid}")
def article(aid: str):
    a = store().article(aid)
    if a is None:
        raise HTTPException(404, "no such article")
    return a


@api.get("/graph")
def graph(as_of: str | None = None, min_status: str = "reported"):
    if min_status not in STATUSES:
        raise HTTPException(422, f"min_status must be one of {STATUSES}")
    return store().graph(as_of, min_status)


@api.get("/entities/{eid}")
def entity(eid: str):
    e = store().entity(eid)
    if e is None:
        raise HTTPException(404, "no such entity")
    return e


@api.get("/edges/{edge_id}/evidence")
def evidence(edge_id: str):
    e = store().evidence(edge_id)
    if e is None:
        raise HTTPException(404, "no such edge")
    return e


@api.get("/search")
def search(q: str, mode: str = "hybrid", k: int = Query(10, ge=1, le=50), debug: bool = False):
    if mode not in MODES:
        raise HTTPException(422, f"mode must be one of {MODES}")
    from yarn.retrieval.search import search_debug

    hits, info = search_debug(q, mode=mode, k=k)
    st = store()
    results = []
    for h in hits:
        r = {
            **{
                k_: h[k_]
                for k_ in ("chunk_id", "article_id", "outlet", "published_at", "title", "rank", "score")
            },
            "snippet": h["text"][:300],
            "entity_ids": sorted(st.chunk_entities.get(h["chunk_id"], ())),
            "claim_ids": sorted(st.chunk_claims.get(h["chunk_id"], ())),
        }
        if debug:
            r["debug"] = {**h["components"], "final_rank": h["rank"], "final_score": round(h["score"], 4)}
        results.append(r)
    out = {"query": q, "mode": mode, "results": results}
    if debug:
        out["linked"] = info.get("linked", {})
        out["paths"] = info.get("paths", [])
    return out


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    scope: Literal["local", "global"] = "local"


@api.post("/ask")
def ask(body: AskBody):
    """Cited answer (§9.6). The board's timeline date, if set, is the answer's as-of date.
    scope="global" answers story-wide questions from community summaries (Phase 10; no as_of)."""
    if body.scope == "global":
        from yarn.answer.global_ask import run_global

        try:
            return run_global(body.question)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
    from yarn.answer.ask import ask as run_ask

    return run_ask(body.question, body.as_of)


@api.get("/communities")
def communities():
    """Leiden communities with their cited summaries (Phase 10), or 404 before `pin communities`."""
    from yarn.graph.communities import load

    data = load()
    if data is None:
        raise HTTPException(404, "run `pin communities` first")
    return data


class InvestigateBody(BaseModel):
    task: str = Field(min_length=5, max_length=800)


@api.post("/investigate")
def investigate(body: InvestigateBody):
    """§13: the agent's events as server-sent events (plan, tool_call, tool_result, hypothesis, draft,
    verify, final). A sync generator: FastAPI runs it in a worker thread."""
    from yarn.agent.loop import investigate as run

    def events():
        try:
            for ev in run(body.task):
                yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
        except Exception as e:  # surface failures in the stream instead of a broken connection
            yield f"event: error\ndata: {json.dumps({'type': 'error', 'message': str(e)[:300]})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@api.get("/eval")
def evaluation():
    """What was measured, how, and the latest results: the app's Evaluation page."""
    from yarn.evaluation.report import build_report

    return build_report()


@api.post("/reload")
def reload() -> dict:
    """Re-read the pipeline outputs after `pin load` without restarting the server."""
    store.cache_clear()
    return {"ok": True}


# The contract (§10) lives at the root; the same routes under /api serve the web app, whose own
# paths (/, /assets) would otherwise collide with them.
app.include_router(api)
app.include_router(api, prefix="/api")

DIST = ROOT / "web" / "dist"
if DIST.exists():  # the built React app, served from the same origin
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/")
    def index():
        return FileResponse(Path(DIST / "index.html"))
