"""CI eval gate (PROJECT_YARN.md §16): retrieval nDCG@10 on the frozen demo corpus vs eval/baseline.json.

    YARN_DATA=demo uv run python scripts/ci_eval.py            # compare, exit 1 on a regression
    YARN_DATA=demo uv run python scripts/ci_eval.py --write    # (re)write the baseline

Labels are the gold relevance labels (eval/labels.jsonl, model-judged, human overrides win),
restricted to the chunks that exist in the corpus being evaluated; questions with no relevant chunk
there are skipped. No LLM calls.
"""

from __future__ import annotations

import argparse
import json
import sys

from yarn.config import DATA, ROOT
from yarn.evaluation.judge import load_gold, load_labels
from yarn.evaluation.run import CONFIGS, answerable, score
from yarn.retrieval.search import chunks_by_id

BASELINE = ROOT / "eval" / "baseline.json"
TOLERANCE = 0.03


def run() -> dict:
    corpus = set(chunks_by_id())
    labels = {k: v for k, v in load_labels().items() if k[1] in corpus}
    relevant = {qid for (qid, _), r in labels.items() if r["grade"] > 0}
    gold = [q for q in answerable(load_gold()) if q["id"] in relevant]
    s = score(gold, CONFIGS, labels)
    return {
        "corpus": DATA.name,
        "chunks": len(corpus),
        "questions": len(gold),
        "labels": len(labels),
        "ndcg@10": {k: round(v["ndcg@10"], 4) for k, v in s.items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write eval/baseline.json instead of comparing")
    args = ap.parse_args()
    out = run()
    print(json.dumps(out, indent=1))
    if args.write:
        BASELINE.write_text(json.dumps({**out, "tolerance": TOLERANCE}, indent=1) + "\n")
        print("baseline written:", BASELINE.relative_to(ROOT))
        return 0
    base = json.loads(BASELINE.read_text())
    if base["corpus"] != out["corpus"] or base["questions"] != out["questions"]:
        print(f"baseline is for {base['corpus']} with {base['questions']} questions: rebuild it with --write")
        return 1
    failed = []
    print(f"\n{'config':16} {'baseline':>9} {'now':>8} {'delta':>8}")
    for k, b in base["ndcg@10"].items():
        now = out["ndcg@10"].get(k, 0.0)
        bad = now < b - base.get("tolerance", TOLERANCE)
        failed += [k] if bad else []
        print(f"{k:16} {b:9.4f} {now:8.4f} {now - b:+8.4f} {'FAIL' if bad else 'ok'}")
    if failed:
        print(f"\nnDCG@10 dropped more than {TOLERANCE} below baseline: {', '.join(failed)}")
        return 1
    print("\neval gate passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
