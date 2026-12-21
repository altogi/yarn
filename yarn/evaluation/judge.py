"""Pooled relevance labels (PROJECT_YARN.md §12.2).

For each gold question, the top 20 chunks of every retriever are pooled, and REASON_MODEL grades each
pooled chunk 0 (irrelevant), 1 (related) or 2 (answers it), with a one-line rationale. Labels are
appended to eval/labels.jsonl and never re-judged; human overrides (`pin label --set`) win.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime

import yaml

from yarn import llm
from yarn.config import ROOT, settings

GOLD = ROOT / "eval" / "gold.yaml"
LABELS = ROOT / "eval" / "labels.jsonl"
HUMAN = ROOT / "eval" / "labels_human.jsonl"
BATCH = 15
_WRITE = threading.Lock()

SYSTEM = """You grade search results for a news-investigation tool. The corpus is news and official
statements about Nvidia chips allegedly diverted to China through Megaspeed, the Super Micro criminal
case in New York, and allegations about Alice Huang and Jensen Huang.

For each passage, decide how useful it is for answering the question:

- 2 = answers it: the passage states facts that answer the question, fully or a substantial part
      of it (for a multi-part question, one important part is enough).
- 1 = related: about the same people, companies or events, and useful background, but it does not
      contain the asked-for fact.
- 0 = irrelevant: off-topic, or only shares a name or keyword.

Judge only from the passage text. A reference answer is given to tell you what the question is after;
it may be incomplete, and a passage can answer the question with facts the reference doesn't mention.
Status words matter: a passage saying something is *alleged* can still answer a question about what was
alleged. Write each rationale in one short line. Grade every passage, using its id (P1, P2, ...).
Call the record_grades tool once with all grades."""

TOOL = {
    "name": "record_grades",
    "description": "Record one relevance grade per passage.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["grades"],
        "properties": {
            "grades": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "grade", "rationale"],
                    "properties": {
                        "id": {"type": "string"},
                        "grade": {"type": "integer", "enum": [0, 1, 2]},
                        "rationale": {"type": "string"},
                    },
                },
            }
        },
    },
}


def prompt_version() -> str:
    return hashlib.sha1((SYSTEM + json.dumps(TOOL, sort_keys=True)).encode()).hexdigest()[:8]


def load_gold() -> list[dict]:
    return yaml.safe_load(GOLD.read_text())


def load_labels() -> dict[tuple[str, str], dict]:
    """(qid, chunk_id) -> label row. Human labels override model labels."""
    out: dict[tuple[str, str], dict] = {}
    for path in (LABELS, HUMAN):
        if path.exists():
            for line in path.read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    out[(r["qid"], r["chunk_id"])] = r
    return out


def judge(q: dict, chunk_ids: list[str], texts: dict[str, str]) -> list[dict]:
    """Grade chunks for one question in batches; returns new label rows (already appended to disk)."""
    rows = []
    for i in range(0, len(chunk_ids), BATCH):
        batch = chunk_ids[i : i + BATCH]
        passages = "\n\n".join(
            f'<passage id="P{j + 1}">\n{texts[c]}\n</passage>' for j, c in enumerate(batch)
        )
        user = (
            f"Question: {q['question']}\nReference answer: {q['expect']}\n\n{passages}\n\n"
            f"Grade all {len(batch)} passages."
        )
        grades = _call(user, len(batch))
        for j, c in enumerate(batch):
            g = grades.get(f"P{j + 1}")
            if g is None:
                continue
            rows.append(
                {
                    "qid": q["id"],
                    "chunk_id": c,
                    "grade": g["grade"],
                    "rationale": g["rationale"],
                    "judged_by": "model",
                    "model": settings.reason_model,
                    "prompt_version": prompt_version(),
                    "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                }
            )
    with _WRITE, LABELS.open("a") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows


def _call(user: str, n: int) -> dict[str, dict]:
    system = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    messages = [{"role": "user", "content": user}]
    for _ in range(2):
        msg = llm.create(
            "phase5",
            "judge",
            model=settings.reason_model,
            max_tokens=6000,
            system=system,
            tools=[TOOL],
            tool_choice={"type": "auto"},
            output_config={"effort": "medium"},
            messages=messages,
        )
        tool = next((b for b in msg.content if b.type == "tool_use"), None)
        if tool is not None:
            return {g["id"]: g for g in tool.input["grades"]}
        messages = messages + [
            {
                "role": "assistant",
                "content": [b.model_dump() for b in msg.content if b.type == "text"] or "…",
            },
            {"role": "user", "content": f"Please call record_grades now with all {n} grades."},
        ]
    return {}
