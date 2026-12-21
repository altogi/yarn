"""Answer metrics (§12.3): citation precision, abstention accuracy, status accuracy, correctness.

Each gold question is answered by Ask mode; REASON_MODEL then judges the answer sentence by sentence
against the blocks it cites, and the whole answer against the gold `expect` note.
"""

from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from yarn import llm
from yarn.answer.ask import CITE, ask
from yarn.answer.context import build_context
from yarn.config import CACHE, ROOT, settings
from yarn.evaluation.judge import load_gold

RESULTS = ROOT / "eval" / "results"
BULLET = re.compile(r"^(?:[-•]|\*(?!\*)|\d+\.)\s+")
SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z*\"“(\-])")

JUDGE = """You check answers written by a news-investigation assistant. You get the question, a
reference note from the question's author, the answer split into numbered sentences (with the
citation ids each sentence carries), and the text of every cited block.

For each sentence decide:
- factual: false for pure framing with no checkable content ("Hop by hop:"), true otherwise.
- support: "yes" if every factual statement in it is supported by the blocks IT cites (status words
  included: "charged" needs a block saying charged, "admitted" needs admitted, etc.); "partial" if some
  of it is; "no" if none or if it has no citations; "n/a" if not factual.

Then judge the whole answer:
- correctness against the reference note: "correct" (covers the reference's main point), "partial",
  "incorrect", or "abstained" (the answer declines to answer). For questions the reference marks
  "Abstain", an abstention or an explicit "none / no source reports it" is "correct".
- status_ok: true if the answer keeps reported / alleged / charged / admitted / pleaded guilty apart
  and never states an allegation or a charge as established fact.

Call record_judgement once."""

TOOL = {
    "name": "record_judgement",
    "description": "Record the per-sentence and whole-answer judgement.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["sentences", "correctness", "status_ok", "note"],
        "properties": {
            "sentences": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["n", "factual", "support"],
                    "properties": {
                        "n": {"type": "integer"},
                        "factual": {"type": "boolean"},
                        "support": {"type": "string", "enum": ["yes", "partial", "no", "n/a"]},
                    },
                },
            },
            "correctness": {"type": "string", "enum": ["correct", "partial", "incorrect", "abstained"]},
            "status_ok": {"type": "boolean"},
            "note": {"type": "string"},
        },
    },
}


def sentences(md: str) -> list[str]:
    out = []
    for line in md.splitlines():
        line = BULLET.sub("", line.strip())
        if line:
            out.extend(s.strip() for s in SPLIT.split(line) if s.strip())
    return out


def judge_answer(q: dict, ans: dict, block_text: dict[str, str]) -> dict:
    sents = sentences(ans["answer_markdown"])
    numbered = "\n".join(
        f"{i}. {s}  (cites: {', '.join(CITE.findall(s)) or 'none'})" for i, s in enumerate(sents, 1)
    )
    cited = "\n\n".join(f"[{c}] {block_text[c]}" for c in ans["citations"] if c in block_text)
    user = (
        f"Question: {q['question']}\nReference note: {q['expect']}\n\nAnswer sentences:\n{numbered}\n\n"
        f"Cited blocks:\n\n{cited or '(none)'}"
    )
    key = hashlib.sha1(f"{settings.reason_model}|{JUDGE}|{json.dumps(TOOL)}|{user}".encode()).hexdigest()
    path = CACHE / "judge_answer" / f"{key}.json"
    if path.exists():
        j = json.loads(path.read_text())
        j["sentence_text"] = sents
        return j
    msg = llm.create(
        "phase7",
        "judge_answer",
        model=settings.reason_model,
        max_tokens=4000,
        system=[{"type": "text", "text": JUDGE, "cache_control": {"type": "ephemeral"}}],
        tools=[TOOL],
        tool_choice={"type": "auto"},
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": user}],
    )
    tool = next((b for b in msg.content if b.type == "tool_use"), None)
    j = (
        dict(tool.input)
        if tool
        else {"sentences": [], "correctness": "incorrect", "status_ok": False, "note": "no judgement"}
    )
    if tool:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(j, ensure_ascii=False))
    j["sentence_text"] = sents
    return j


def one(q: dict) -> dict:
    ans = ask(q["question"])
    ctx = build_context(q["question"])  # cached retrieval: same context the answer saw
    texts = {b.id: b.text for b in ctx.blocks}
    return {"id": q["id"], "type": q["type"], "answer": ans, "judgement": judge_answer(q, ans, texts)}


def summarise(rows: list[dict]) -> dict:
    fact = [s for r in rows for s in r["judgement"]["sentences"] if s["factual"]]
    cited = [
        s
        for r in rows
        for i, s in enumerate(r["judgement"]["sentences"])
        if s["factual"]
        and CITE.search(
            r["judgement"]["sentence_text"][i] if i < len(r["judgement"]["sentence_text"]) else ""
        )
    ]
    yes = sum(s["support"] == "yes" for s in cited)
    part = sum(s["support"] == "partial" for s in cited)
    un = [r for r in rows if r["type"] == "unanswerable"]
    ans = [r for r in rows if r["type"] != "unanswerable"]
    by = lambda rs, k: sum(r["judgement"]["correctness"] == k for r in rs)  # noqa: E731
    return {
        "n": len(rows),
        "citation_precision": round(yes / len(cited), 3) if cited else None,
        "citation_precision_lenient": round((yes + 0.5 * part) / len(cited), 3) if cited else None,
        "citation_coverage": round(len(cited) / len(fact), 3) if fact else None,
        "unknown_citations": sum(len(r["answer"]["unknown_citations"]) for r in rows),
        "abstention_accuracy": f"{by(un, 'correct') + by(un, 'abstained')}/{len(un)}",
        "false_abstentions": sum(r["answer"]["abstained"] for r in ans),
        "status_ok": f"{sum(r['judgement']['status_ok'] for r in rows)}/{len(rows)}",
        "correctness_answerable": {k: by(ans, k) for k in ("correct", "partial", "incorrect", "abstained")},
    }


def run_answers(ids: list[str] | None = None, workers: int = 4) -> dict:
    gold = [q for q in load_gold() if not ids or q["id"] in ids]
    for q in gold:  # retrieval runs serially (local models); the API calls in parallel
        build_context(q["question"])

    def safe(q: dict) -> dict:
        try:
            return one(q)
        except Exception as e:  # an API error on one question shouldn't lose the rest
            return {"id": q["id"], "error": f"{type(e).__name__}: {str(e)[:200]}"}

    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(safe, gold))
    rows = [r for r in results if "error" not in r]
    errors = [r for r in results if "error" in r]
    out = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "summary": summarise(rows),
        "errors": errors,
        "rows": rows,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"answers_{out['ts'].replace(':', '')}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    out["path"] = str(path.relative_to(ROOT))
    return out
