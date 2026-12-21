"""Phase 4 acceptance: expected-board recall with exact status, plus the identity checks."""

import json
import sys

import yaml

from yarn.config import FIXTURES, PROCESSED
from yarn.graph.db import driver

EXPECTED = yaml.safe_load((FIXTURES / "expected_board.yaml").read_text())

Q_EDGE = """
MATCH (a:Entity {canonical_name: $s})-[y:YARN {predicate: $p}]->(b:Entity {canonical_name: $o})
RETURN y.status AS status, y.n_sources AS n, y.disputed AS disputed, y.qualifiers AS qualifiers
"""
Q_76 = """
MATCH p = allShortestPaths(
  (a:Person {canonical_name: 'Jensen Huang'})-[:YARN*..4]-(b:Organization {canonical_name: 'Super Micro Computer'}))
RETURN [n IN nodes(p) | n.canonical_name] AS nodes,
       [r IN relationships(p) | r.predicate + ' (' + r.status + ', ' + toString(r.n_sources) + ' sources)'] AS hops
"""


def main() -> int:
    rows, hits = [], 0
    with driver().session() as s:
        for e in EXPECTED:
            r = s.run(Q_EDGE, s=e["subject"], p=e["predicate"], o=e["object"]).single()
            got = dict(r) if r else None
            ok = bool(got) and got["status"] == e["status"]
            if ok and e.get("disputed"):
                ok = got["disputed"] is True
            if ok and e.get("qualifier"):
                ok = e["qualifier"] in (got["qualifiers"] or [])
            hits += ok
            rows.append((ok, e, got))
        ids = {
            n: s.run("MATCH (e:Entity {canonical_name: $n}) RETURN collect(e.id) AS ids", n=n).single()["ids"]
            for n in (
                "Alice Huang",
                "Jensen Huang",
                "Shuwei Shao",
                "Shiwei Yang",
                "US Department of Justice",
                "US Attorney's Office for the Southern District of New York",
            )
        }
        sdny_part = s.run(
            "MATCH (:Entity {canonical_name: \"US Attorney's Office for the Southern District of "
            "New York\"})-[y:YARN {predicate: 'PART_OF'}]->(:Entity {canonical_name: "
            "'US Department of Justice'}) RETURN y.status AS st"
        ).single()
        paths = [dict(r) for r in s.run(Q_76)]
    for ok, e, got in rows:
        mark = "OK  " if ok else "MISS"
        print(
            f"{mark} {e['subject']} -{e['predicate']}-> {e['object']} want {e['status']}"
            f"{' disputed' if e.get('disputed') else ''}{' ' + e['qualifier'] if e.get('qualifier') else ''}"
            f" | got {got}"
        )
    recall = hits / len(EXPECTED)
    checks = {
        "board_recall_exact_status": f"{hits}/{len(EXPECTED)} = {recall:.0%}",
        "alice_ne_jensen": len(ids["Alice Huang"]) == 1 and ids["Alice Huang"] != ids["Jensen Huang"],
        "shao_ne_yang": len(ids["Shuwei Shao"]) == 1 and ids["Shuwei Shao"] != ids["Shiwei Yang"],
        "sdny_not_merged_into_doj": bool(ids["US Attorney's Office for the Southern District of New York"])
        and ids["US Department of Justice"]
        != ids["US Attorney's Office for the Southern District of New York"],
        "sdny_part_of_doj_edge": bool(sdny_part),
        "query_7_6_paths": paths,
    }
    print(json.dumps(checks, indent=1, ensure_ascii=False))
    (PROCESSED / "phase4_board.json").write_text(
        json.dumps(
            {"checks": checks, "rows": [{"ok": ok, "expected": e, "got": got} for ok, e, got in rows]},
            indent=1,
            ensure_ascii=False,
        )
    )
    must = ("alice_ne_jensen", "shao_ne_yang", "sdny_not_merged_into_doj", "query_7_6_paths")
    passed = recall >= 0.8 and all(checks[k] for k in must)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
