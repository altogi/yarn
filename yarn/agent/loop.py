"""The investigator (PROJECT_YARN.md §13): a plain tool-use loop with the Anthropic SDK. No framework.

    plan -> gather (tools) -> hypothesise -> disconfirm (look for denials) -> draft
         -> verify (a separate call checks every sentence against its cited evidence; drops what fails)
         -> brief

`investigate(task)` is a generator of events: plan, tool_call, tool_result, hypothesis, draft, verify,
final (and budget, error). The API streams them as server-sent events; the eval collects them.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

from yarn import llm
from yarn.agent.tools import SCHEMAS, TOOLS
from yarn.answer.context import claim_line
from yarn.api.store import store
from yarn.config import settings

PHASE = "phase8"
ID = re.compile(r"\[((?:a_[0-9a-f]{12}_c\d{3})|(?:cl_[0-9a-f]{12}))\]")
CITES_AFTER_STOP = re.compile(r"([.!?])\s*((?:\[(?:a_[0-9a-f]{12}_c\d{3}|cl_[0-9a-f]{12})\])+)")
RESULT_CHARS = 7000  # a tool result is truncated to this many characters of JSON

SYSTEM = """You are an investigator working on one news story: Nvidia chips allegedly diverted to
China through the Singapore firm Megaspeed, the Super Micro export-control criminal case in New York
(United States v. Liaw, et al.), and allegations about Alice Huang and Nvidia's Jensen Huang. You work
only from the tools, which read a corpus of news articles and official statements and a knowledge
graph of sourced claims. Every claim has a status, from weakest to strongest: reported,
alleged_by_officials, charged, confirmed_by_party, admitted, pleaded_guilty, convicted.

Method:
1. Plan: call record_plan first. Restate the task and list 2-5 sub-questions.
2. Gather: use the data tools. graph_neighbors and graph_path are cheap and show statuses; search finds
   passages; get_claim shows every quote for one claim. Record what you learn as claim ids and chunk
   ids.
3. Hypothesise: call record_hypothesis with your current best answer and confidence.
4. Disconfirm: before drafting, look explicitly for denials, disputes and contradicting sources
   (e.g. search "<entity> denies", get_claim on disputed claims). Say what you found.
5. Draft: call submit_draft. Every sentence of answer_markdown ends with at least one citation in
   square brackets: a chunk id like [a_c2ed59a526e7_c004] or a claim id like [cl_d579dbac2b64], exactly
   as the tools returned them. Keep status language: "reported", "officials allege", "prosecutors
   allege/charged", "confirmed", "admitted", "pleaded guilty". Never state an allegation or a charge as
   fact; defendants are presumed innocent. Keep conflicting figures apart, each with its source. Put
   what you could not establish in open_questions.

You have a budget of {max_tools} data-tool calls. Be efficient: combine what you can, and stop
gathering once the sub-questions are answered. Keep the brief concise (roughly 150-400 words)."""

CONTROL = [
    {
        "name": "record_plan",
        "description": "Record the plan: the task restated and 2-5 sub-questions.",
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["task", "sub_questions"],
            "properties": {
                "task": {"type": "string"},
                "sub_questions": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "record_hypothesis",
        "description": "Record the current best answer and how confident you are, before looking for contrary evidence.",
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["hypothesis", "confidence"],
            "properties": {
                "hypothesis": {"type": "string"},
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            },
        },
    },
    {
        "name": "submit_draft",
        "description": "Submit the brief. It is then verified sentence by sentence against the cited evidence.",
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["answer_markdown", "confidence", "evidence", "open_questions"],
            "properties": {
                "answer_markdown": {"type": "string"},
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                "evidence": {
                    "type": "array",
                    "description": "The evidence table: one row per key finding.",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["finding", "status", "ids"],
                        "properties": {
                            "finding": {"type": "string"},
                            "status": {"type": "string"},
                            "ids": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
                "open_questions": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
]

VERIFY_SYSTEM = """You verify an investigator's brief. You get numbered sentences, each with the ids it
cites, and the text of every cited item. For each sentence decide whether the cited items support it,
including its status words ("charged" needs a charge, "admitted" an admission; an allegation stated as
fact is not supported). Framing sentences with no factual content are "n/a". Call record_verification."""

VERIFY_TOOL = {
    "name": "record_verification",
    "description": "Per-sentence verdicts.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["verdicts"],
        "properties": {
            "verdicts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["n", "verdict", "reason"],
                    "properties": {
                        "n": {"type": "integer"},
                        "verdict": {"type": "string", "enum": ["supported", "partial", "unsupported", "n/a"]},
                        "reason": {"type": "string"},
                    },
                },
            }
        },
    },
}


@dataclass
class Budget:
    max_tools: int = 12  # data-tool calls
    max_tokens: int = 400_000  # input + output tokens across all calls, cache reads included
    max_seconds: float = 180.0
    max_revisions: int = 1  # times the agent may revise after a failed verification
    min_tools: int = 0  # exploration floor: a draft is refused before this many data-tool calls


@dataclass
class Run:
    tools: int = 0
    tokens: int = 0
    calls: int = 0
    t0: float = field(default_factory=time.time)
    seen: dict = field(default_factory=dict)  # id -> text, for the verifier

    def seconds(self) -> float:
        return round(time.time() - self.t0, 1)


def _call(run: Run, purpose: str, phase: str = PHASE, **kw):
    msg = llm.create(phase, purpose, model=settings.reason_model, **kw)
    u = msg.usage
    run.calls += 1
    run.tokens += (
        (u.input_tokens or 0)
        + (u.output_tokens or 0)
        + (u.cache_read_input_tokens or 0)
        + (u.cache_creation_input_tokens or 0)
    )
    return msg


def _evidence_text(item_id: str) -> str | None:
    st = store()
    if item_id.startswith("cl_"):
        claims, _ = st.snapshot(None)
        c = next((c for c in claims if c["id"] == item_id), None)
        if c is None:
            return None
        names = {e: v["canonical_name"] for e, v in st.entities.items()}
        quotes = [f'"{e["quote"]}" ({e["outlet"]}, {e["published_at"]})' for e in c["support"][:3]]
        quotes += [f'DISPUTED: "{e["quote"]}" ({e["outlet"]})' for e in c["dispute"][:2]]
        return claim_line(c, names) + " | " + " | ".join(quotes)
    ch = st.chunks.get(item_id)
    if ch is None:
        return None
    a = st.articles.get(ch["article_id"], {})
    return f"{ch['text']} ({a.get('outlet')}, {a.get('published_at')})"


def _sentences(md: str) -> list[str]:
    from yarn.evaluation.answers import sentences

    return sentences(md)


def normalise_cites(md: str) -> str:
    """'fact. [id] Next' -> 'fact [id]. Next', so each sentence carries its own citations."""
    return CITES_AFTER_STOP.sub(r" \2\1", md)


def cited_sentences(md: str) -> list[tuple[str, list[str], bool]]:
    """(sentence, ids, own) per sentence. A sentence with no citation of its own borrows the ids of the
    next cited sentence in the same line or bullet ("**Chang, 53.** He was a manager [id]."): writers
    cite once per short run of sentences, and judging the lead-in alone would drop a true statement."""
    out = []
    for line in normalise_cites(md).splitlines():
        group = _sentences(line)
        for i, sent in enumerate(group):
            own = ID.findall(sent)
            ids = own or next((ID.findall(t) for t in group[i + 1 :] if ID.findall(t)), [])
            out.append((sent, ids, bool(own)))
    return out


def verify(run: Run, draft: dict, phase: str = PHASE) -> dict:
    """A separate call checks every sentence against the text of the ids it cites."""
    triples = cited_sentences(draft["answer_markdown"])
    ids = sorted({i for _, cs, _ in triples for i in cs})
    texts = {i: _evidence_text(i) for i in ids}
    unknown = [i for i, t in texts.items() if t is None]
    numbered = "\n".join(
        f"{n}. {s}  (cites: {', '.join(cs) or 'none'}{'' if own or not cs else ', from the next sentence'})"
        for n, (s, cs, own) in enumerate(triples, 1)
    )
    items = "\n\n".join(f"[{i}] {t[:1500]}" for i, t in texts.items() if t)
    msg = _call(
        run,
        "verify",
        phase,
        max_tokens=4000,
        system=[{"type": "text", "text": VERIFY_SYSTEM, "cache_control": {"type": "ephemeral"}}],
        tools=[VERIFY_TOOL],
        tool_choice={"type": "auto"},
        output_config={"effort": "medium"},
        messages=[
            {"role": "user", "content": f"Sentences:\n{numbered}\n\nCited items:\n\n{items or '(none)'}"}
        ],
    )
    tool = next((b for b in msg.content if b.type == "tool_use"), None)
    verdicts = {v["n"]: v for v in (tool.input["verdicts"] if tool else [])}
    kept, dropped = [], []
    for n, (s, cites, _own) in enumerate(triples, 1):
        v = verdicts.get(n, {"verdict": "unsupported", "reason": "no verdict"})
        bad = v["verdict"] == "unsupported" or (
            v["verdict"] != "n/a" and (not cites or any(c in unknown for c in cites))
        )
        (dropped if bad else kept).append({"n": n, "sentence": s, **v})
    factual = [k for k in kept if k["verdict"] != "n/a"] + dropped
    return {
        "kept": kept,
        "dropped": dropped,
        "unknown_ids": unknown,
        "passed": not dropped,
        "support_rate": round(sum(k["verdict"] == "supported" for k in kept) / len(factual), 3)
        if factual
        else None,
    }


def _prune(md: str, dropped: list[dict]) -> str:
    """Remove dropped sentences from the markdown; drop bullets left empty.

    A sentence that had no citation of its own borrowed the next cited sentence's ids
    (`cited_sentences`). If that sentence is dropped, the borrowers lose their support too."""
    gone = {d["sentence"] for d in dropped}
    for line in md.splitlines():
        group = _sentences(normalise_cites(line))
        for i, sent in enumerate(group):
            if ID.findall(sent):
                continue
            nxt = next((t for t in group[i + 1 :] if ID.findall(t)), None)
            if nxt in gone:
                gone.add(sent)
    out = md
    for sent in sorted(gone, key=len, reverse=True):
        out = out.replace(sent, "")
    empty_bullet = re.compile(r"^\s*[-*•]\s*(\*\*[^*]*\*\*)?\s*$")
    lines = [ln for ln in out.splitlines() if not empty_bullet.match(ln)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _summarise_result(name: str, res: dict) -> str:
    if "error" in res:
        return res["error"]
    if name == "search":
        return f"{len(res['results'])} passages: " + "; ".join(
            f"{r['outlet']} {r['date']}" for r in res["results"][:4]
        )
    if name == "graph_neighbors":
        return f"{res['entity']['name']}: {len(res['claims'])} claims"
    if name == "graph_path":
        return f"{len(res['paths'])} paths"
    if name == "cypher_read":
        return f"{len(res['rows'])} rows in {res['ms']} ms"
    if name == "get_article":
        return f"{res['outlet']}: {res['title']}"
    if name == "get_claim":
        return (
            f"{res['claim'][:100]} ({len(res['supporting'])} supporting, {len(res['disputing'])} disputing)"
        )
    return "ok"


def investigate(task: str, budget: Budget | None = None):
    b = budget or Budget()
    run = Run()
    system = [
        {"type": "text", "text": SYSTEM.format(max_tools=b.max_tools), "cache_control": {"type": "ephemeral"}}
    ]
    tools = SCHEMAS + CONTROL
    messages: list[dict] = [{"role": "user", "content": f"Task: {task}"}]
    draft, revisions, nudged = None, 0, False
    hypothesis_at: int | None = None  # data-tool count when the hypothesis was recorded

    def stats() -> dict:
        return {
            "tool_calls": run.tools,
            "llm_calls": run.calls,
            "tokens": run.tokens,
            "seconds": run.seconds(),
        }

    while True:
        over = run.tokens > b.max_tokens or run.seconds() > b.max_seconds
        if over and nudged:
            yield {"type": "budget", "reason": "token or time limit reached", **stats()}
            break
        msg = _call(
            run,
            "agent",
            max_tokens=6000,
            system=system,
            tools=tools,
            tool_choice={"type": "auto"},
            output_config={"effort": "medium"},
            messages=messages,
        )
        messages.append({"role": "assistant", "content": msg.content})
        uses = [blk for blk in msg.content if blk.type == "tool_use"]
        text = " ".join(blk.text for blk in msg.content if blk.type == "text").strip()
        if text:
            yield {"type": "thought", "text": text[:1000]}
        if not uses:
            if nudged:
                yield {"type": "error", "message": "the agent stopped without a draft", **stats()}
                break
            messages.append({"role": "user", "content": "Please continue; finish by calling submit_draft."})
            nudged = True
            continue

        results, submitted, submitted_id = [], None, None
        for u in uses:
            if u.name == "record_plan":
                yield {"type": "plan", **u.input}
                out = {"ok": True}
            elif u.name == "record_hypothesis":
                hypothesis_at = run.tools
                yield {"type": "hypothesis", **u.input}
                out = {
                    "ok": True,
                    "next": "now look for denials and contradicting sources, then submit_draft",
                }
            elif u.name == "submit_draft":
                exhausted = run.tools >= b.max_tools or over
                if hypothesis_at is None and not exhausted:
                    out = {
                        "error": "not yet: call record_hypothesis first, then look for denials or contrary evidence."
                    }
                elif run.tools < b.min_tools and not exhausted:
                    out = {
                        "error": f"not yet: you have used {run.tools} of a minimum {b.min_tools} data-tool calls. "
                        "Check the sub-questions you have covered least, then submit_draft."
                    }
                elif hypothesis_at is not None and run.tools <= hypothesis_at and not exhausted:
                    out = {
                        "error": "not yet: after the hypothesis, make at least one disconfirming tool call "
                        "(search for denials, get_claim on disputed claims), then submit_draft."
                    }
                else:
                    submitted, submitted_id = dict(u.input), u.id
                    out = {"ok": True}
            elif u.name in TOOLS:
                if run.tools >= b.max_tools or over:
                    out = {
                        "error": "budget exhausted: no more data tools. Call submit_draft now with what you have."
                    }
                    nudged = True
                else:
                    run.tools += 1
                    yield {"type": "tool_call", "n": run.tools, "name": u.name, "input": u.input}
                    t0 = time.time()
                    try:
                        out = TOOLS[u.name](**u.input)
                    except Exception as e:  # a bad argument must not kill the run
                        out = {"error": f"{type(e).__name__}: {e}"}
                    yield {
                        "type": "tool_result",
                        "n": run.tools,
                        "name": u.name,
                        "summary": _summarise_result(u.name, out),
                        "entity_ids": out.get("_entity_ids", []),
                        "claim_ids": out.get("_claim_ids", []),
                        "ms": round((time.time() - t0) * 1000),
                    }
                    out = {k: v for k, v in out.items() if not k.startswith("_")}
            else:
                out = {"error": f"unknown tool {u.name}"}
            body = json.dumps(out, ensure_ascii=False, default=str)
            if len(body) > RESULT_CHARS:
                body = body[:RESULT_CHARS] + ' …(truncated)"'
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": body})

        if submitted is None:
            messages.append({"role": "user", "content": results})
            continue

        draft = submitted
        yield {
            "type": "draft",
            "answer_markdown": draft["answer_markdown"],
            "confidence": draft["confidence"],
        }
        v = verify(run, draft)
        yield {
            "type": "verify",
            "passed": v["passed"],
            "support_rate": v["support_rate"],
            "dropped": [{"sentence": d["sentence"], "reason": d["reason"]} for d in v["dropped"]],
            "unknown_ids": v["unknown_ids"],
        }
        can_revise = (
            revisions < b.max_revisions
            and run.seconds() < b.max_seconds * 0.75
            and run.tokens < b.max_tokens * 0.75
        )
        if v["passed"] or not can_revise:
            break
        revisions += 1
        feedback = "The verifier could not support these sentences:\n" + "\n".join(
            f"- {d['sentence']} ({d['reason']})" for d in v["dropped"]
        )
        feedback += "\nFix them (gather evidence if needed, or remove them) and call submit_draft again."
        messages.append(
            {
                "role": "user",
                "content": [
                    {**r, "content": feedback} if r["tool_use_id"] == submitted_id else r for r in results
                ],
            }
        )
        nudged = False

    if draft is None:
        yield {
            "type": "final",
            "answer_markdown": "",
            "verified": False,
            "evidence": [],
            "open_questions": [],
            "confidence": "low",
            **stats(),
        }
        return
    final_md = normalise_cites(draft["answer_markdown"])
    if not v["passed"]:
        final_md = _prune(final_md, v["dropped"])
    cited = sorted(set(ID.findall(final_md)))
    yield {
        "type": "final",
        "answer_markdown": final_md,
        "confidence": draft["confidence"],
        "evidence": draft["evidence"],
        "open_questions": draft["open_questions"],
        "verified": v["passed"],
        "support_rate": v["support_rate"],
        "dropped": len(v["dropped"]),
        "revisions": revisions,
        "cited_ids": cited,
        "claim_ids": [i for i in cited if i.startswith("cl_")],
        "chunk_ids": [i for i in cited if not i.startswith("cl_")],
        **stats(),
    }
