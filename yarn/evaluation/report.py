"""One JSON document for the app's Evaluation page: what was measured, how, and the results.

It reads the newest result file of each kind under eval/results/ (retrieval, answers, agent) and, for
comparison, the runs made on the first, 82-article corpus (BASELINE). Served at GET /eval and written
to the static site by scripts/build_site.py.
"""

from __future__ import annotations

import json
from collections import Counter

from yarn.config import PROCESSED, ROOT
from yarn.evaluation.judge import load_gold, load_labels

RESULTS = ROOT / "eval" / "results"
# The runs behind the book's numbers, on the corpus of 82 articles (70 headlines, 288 passages).
BASELINE = {
    "corpus": {"articles": 82, "headlines": 70, "chunks": 288, "entities": 102, "threads": 109},
    "retrieval": "2026-12-17T180510.json",
    "answers": "answers_2026-12-18T081624.json",
    "agent": "agent_2026-12-18T082833.json",  # default budget (the 083540 run forced 8 tool calls)
}
METRICS = ("recall@10", "mrr", "ndcg@10", "judged@10", "p50_ms")


def _latest(prefix: str) -> dict | None:
    """Newest result of a kind; retrieval files have no prefix and start with the year."""
    files = sorted(
        p
        for p in RESULTS.glob(f"{prefix}*.json")
        if (prefix or p.name[0].isdigit()) and "site_" not in p.name
    )
    return json.loads(files[-1].read_text()) if files else None


def _load(name: str) -> dict | None:
    p = RESULTS / name
    return json.loads(p.read_text()) if p.exists() else None


def original(qid: str) -> bool:
    """q01 to q30: the gold questions written before the system was built (PROJECT_YARN.md 12.1)."""
    return int(qid[1:]) <= 30


def _retrieval(run: dict | None, per_question: bool, only=None) -> dict | None:
    """`only` restricts the means to a subset of question ids (recomputed from the per-question rows)."""
    if not run:
        return None
    out = {"ts": run["ts"], "n_questions": run["n_questions"], "n_labels": run["n_labels"], "configs": {}}
    for name, c in run["configs"].items():
        row = {m: c.get(m) for m in METRICS}
        row["by_type"] = c["by_type"]
        if only:
            pq = [v for q, v in c["per_question"].items() if only(q)]
            out["n_questions"] = len(pq)
            row = {m: sum(v[m] for v in pq) / len(pq) for m in ("recall@10", "mrr", "ndcg@10")}
        if per_question:
            row["per_question"] = {q: round(v["ndcg@10"], 3) for q, v in c["per_question"].items()}
        out["configs"][name] = row
    out["other"] = run.get("other")
    return out


def _answers(run: dict | None, rows: bool, only=None) -> dict | None:
    if not run:
        return None
    out = {"ts": run["ts"], **run["summary"]}
    if only:
        from yarn.evaluation.answers import summarise

        out = {"ts": run["ts"], **summarise([r for r in run["rows"] if only(r["id"])])}
    if rows:
        out["rows"] = [
            {
                "id": r["id"],
                "type": r["type"],
                "correctness": r["judgement"]["correctness"],
                "status_ok": r["judgement"]["status_ok"],
                "abstained": r["answer"]["abstained"],
            }
            for r in run["rows"]
        ]
    return out


def _agent(run: dict | None, rows: bool) -> dict | None:
    if not run:
        return None
    s = run["summary"]
    keep = ("tasks", "success", "mean_coverage", "status_ok", "verified_first_time", "within_budget")
    out = {"ts": run["ts"], **{k: s.get(k) for k in keep}, "cost_usd": (s.get("cost") or {}).get("usd")}
    if rows:
        out["rows"] = [
            {
                "id": r["id"],
                "task": r["task"],
                "success": r.get("success", False),
                "coverage": (r.get("grades") or {}).get("coverage"),
                "status_ok": (r.get("grades") or {}).get("status_ok"),
                "tool_calls": r.get("tool_calls"),
                "seconds": r.get("seconds"),
                "verified": r.get("verified"),
            }
            for r in run["rows"]
        ]
    return out


def _corpus() -> dict:
    from yarn.api.store import store

    st = store()
    _, yarn = st.snapshot()
    return {
        "articles": len(st.articles),
        "headlines": sum(1 for a in st.articles.values() if not a.get("syndicated_from")),
        "chunks": len(st.chunks),
        "entities": len(st.entities),
        "threads": len(yarn),
        "threads_one_source": sum(1 for y in yarn if y["n_sources"] == 1),
        "threads_three_plus": sum(1 for y in yarn if y["n_sources"] >= 3),
    }


def build_report() -> dict:
    gold = load_gold()
    labels = load_labels()
    known = {json.loads(x)["id"] for x in (PROCESSED / "chunks.jsonl").read_text().splitlines() if x.strip()}
    live = [r for r in labels.values() if r["chunk_id"] in known]
    return {
        "corpus": _corpus(),
        "baseline_corpus": BASELINE["corpus"],
        "gold": {
            "n": len(gold),
            "n_original": sum(original(q["id"]) for q in gold),
            "n_answerable": sum(q["type"] != "unanswerable" for q in gold),
            "types": dict(Counter(q["type"] for q in gold)),
            "questions": [{k: q[k] for k in ("id", "type", "question")} for q in gold],
            "n_labels": len(live),
            "labels_by_grade": {str(g): n for g, n in sorted(Counter(r["grade"] for r in live).items())},
            "labels_by_judge": dict(Counter(r.get("judged_by", "model") for r in live)),
        },
        "retrieval": {
            "now": _retrieval(_latest(""), True),
            "original": _retrieval(_latest(""), False, original),
            "added": _retrieval(_latest(""), False, lambda q: not original(q)),
            "before": _retrieval(_load(BASELINE["retrieval"]), False),
        },
        "answers": {
            "now": _answers(_latest("answers_"), True),
            "original": _answers(_latest("answers_"), False, original),
            "added": _answers(_latest("answers_"), False, lambda q: not original(q)),
            "before": _answers(_load(BASELINE["answers"]), False),
        },
        "agent": {"now": _agent(_latest("agent_"), True), "before": _agent(_load(BASELINE["agent"]), False)},
    }
