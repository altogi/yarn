"""Agent eval (PROJECT_YARN.md §12.3, §13): run the 5 investigation tasks, judge each brief against its
checklist, and report success, tool calls, latency and tokens.

Success = checklist coverage >= 0.8 (partial counts 1/2), status language kept, verifier passed or dropped
at most one sentence, and the run stayed within budget (no `budget` event).
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import yaml

from yarn import llm
from yarn.agent.loop import Budget, investigate
from yarn.config import ROOT, settings
from yarn.llm import USAGE_LOG

TASKS = ROOT / "eval" / "agent_tasks.yaml"
RESULTS = ROOT / "eval" / "results"
PRICES = {
    "claude-opus-5-5": (4, 20, 0.2, 5),
    "claude-sonnet-5-5": (2, 10, 0.1, 2.5),
}  # $/MTok in, out, cache r/w

JUDGE = """You grade an investigator's brief against a checklist written by the task's author. For each
checklist item decide whether the brief covers it ("yes"), covers part of it ("partial") or not ("no").
Equivalent wording counts; the brief needn't use the same words. Then decide status_ok: does the brief
keep reported / alleged / charged / admitted / pleaded guilty apart and never state an allegation or
charge as established fact? Call record_grades."""

TOOL = {
    "name": "record_grades",
    "description": "Checklist grades.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["items", "status_ok", "note"],
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["n", "grade"],
                    "properties": {
                        "n": {"type": "integer"},
                        "grade": {"type": "string", "enum": ["yes", "partial", "no"]},
                    },
                },
            },
            "status_ok": {"type": "boolean"},
            "note": {"type": "string"},
        },
    },
}


def judge(task: dict, final: dict) -> dict:
    items = "\n".join(f"{n}. {c}" for n, c in enumerate(task["checklist"], 1))
    brief = (
        final["answer_markdown"]
        + "\n\nOpen questions:\n"
        + "\n".join(f"- {q}" for q in final["open_questions"])
    )
    msg = llm.create(
        "phase8",
        "judge_agent",
        model=settings.reason_model,
        max_tokens=3000,
        system=[{"type": "text", "text": JUDGE, "cache_control": {"type": "ephemeral"}}],
        tools=[TOOL],
        tool_choice={"type": "auto"},
        output_config={"effort": "medium"},
        messages=[
            {"role": "user", "content": f"Task: {task['task']}\n\nChecklist:\n{items}\n\nBrief:\n{brief}"}
        ],
    )
    tool = next((b for b in msg.content if b.type == "tool_use"), None)
    g = dict(tool.input) if tool else {"items": [], "status_ok": False, "note": "no grades"}
    score = {"yes": 1.0, "partial": 0.5, "no": 0.0}
    g["coverage"] = round(sum(score[i["grade"]] for i in g["items"]) / len(task["checklist"]), 3)
    return g


def run_task(task: dict, budget: Budget) -> dict:
    events, t0 = [], time.time()
    for ev in investigate(task["task"], budget):
        events.append(ev)
    final = next((e for e in reversed(events) if e["type"] == "final"), None)
    over = any(e["type"] == "budget" for e in events)
    row = {"id": task["id"], "task": task["task"], "seconds": round(time.time() - t0, 1), "events": events}
    if final is None or not final["answer_markdown"]:
        return {**row, "success": False, "reason": "no brief"}
    g = judge(task, final)
    ok = g["coverage"] >= 0.8 and g["status_ok"] and final["dropped"] <= 1 and not over
    return {
        **row,
        "final": final,
        "grades": g,
        "success": ok,
        "tool_calls": final["tool_calls"],
        "llm_calls": final["llm_calls"],
        "tokens": final["tokens"],
        "verified": final["verified"],
        "revisions": final["revisions"],
        "within_budget": not over,
    }


def _cost_since(ts: float) -> dict:
    out = {"calls": 0, "usd": 0.0}
    for line in open(USAGE_LOG):
        r = json.loads(line)
        if r.get("timeout") or r["ts"] < ts or r["phase"] != "phase8":
            continue
        p = PRICES.get(r["model"], (0, 0, 0, 0))
        out["calls"] += 1
        out["usd"] += (
            r["input"] * p[0] + r["output"] * p[1] + r["cache_read"] * p[2] + r["cache_write"] * p[3]
        ) / 1e6
    out["usd"] = round(out["usd"], 2)
    return out


def run_agent_eval(ids: list[str] | None = None, workers: int = 2, budget: Budget | None = None) -> dict:
    tasks = [t for t in yaml.safe_load(TASKS.read_text()) if not ids or t["id"] in ids]
    b = budget or Budget()
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        rows = list(ex.map(lambda t: run_task(t, b), tasks))
    done = [r for r in rows if "final" in r]
    summary = {
        "tasks": len(rows),
        "success": f"{sum(r['success'] for r in rows)}/{len(rows)}",
        "mean_coverage": round(sum(r["grades"]["coverage"] for r in done) / len(done), 3) if done else None,
        "status_ok": f"{sum(r['grades']['status_ok'] for r in done)}/{len(rows)}",
        "verified_first_time": f"{sum(r['verified'] and r['revisions'] == 0 for r in done)}/{len(rows)}",
        "within_budget": f"{sum(r.get('within_budget', False) for r in rows)}/{len(rows)}",
        "tool_calls": [r.get("tool_calls") for r in rows],
        "seconds": [r["seconds"] for r in rows],
        "tokens": [r.get("tokens") for r in rows],
        "budget": b.__dict__,
        "model": settings.reason_model,
        "cost": _cost_since(t0),
    }
    out = {"ts": datetime.now().isoformat(timespec="seconds"), "summary": summary, "rows": rows}
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"agent_{out['ts'].replace(':', '')}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    out["path"] = str(path.relative_to(ROOT))
    return out
