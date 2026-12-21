"""Discovery through the GDELT DOC 2.0 API (https://api.gdeltproject.org/api/v2/doc/doc).

GDELT asks for at most one request every 5 seconds, and the DOC API searches a rolling
window of roughly the last three months, whatever start date we ask for.
"""

from __future__ import annotations

import json
import re
import time

import httpx

from yarn.ingest.fetch import USER_AGENT

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
QUERIES = [
    "Megaspeed",
    "Speedmatrix",
    '"Alice Huang" Nvidia',
    '"Super Micro" smuggling',
    "Nvidia chips smuggling",
    # added 2026-12-21 to widen the corpus
    '"Jensen Huang" spy',
    '"Jensen Huang" reinstated',
    '"Jensen Huang" resigns',
    "Supermicro indictment China",
    '"Wally Liaw"',
    "Megaspeed Singapore investigation",
    "Nvidia export controls diversion China",
    '"Operation Gatekeeper" Nvidia',
    "Nvidia Malaysia chips re-export",
]

# A discovered article is taken only if its headline is about this story: the broad queries above
# also return market round-ups and unrelated Nvidia news.
RELEVANT = re.compile(
    r"megaspeed|speedmatrix|alice huang|jensen huang|super ?micro|liaw|gatekeeper"
    r"|(nvidia|ai chip|gpu).*(smuggl|divert|export|china|spy|probe|indict|charg)"
    r"|(smuggl|divert|export|china|spy|probe|indict|charg).*(nvidia|ai chip|gpu)",
    re.I,
)


def relevant(title: str | None) -> bool:
    return bool(title and RELEVANT.search(title))


def gdelt_query(
    q: str,
    start: str = "20251001000000",
    end: str | None = None,
    max_records: int = 250,
    tries: int = 4,
    gap: float = 6.0,
) -> list[dict]:
    params = {
        "query": f"{q} sourcelang:english",
        "mode": "ArtList",
        "format": "json",
        "maxrecords": str(max_records),
        "startdatetime": start,
        "sort": "DateDesc",
    }
    if end:
        params["enddatetime"] = end
    for attempt in range(tries):
        time.sleep(gap * (attempt + 1))
        try:
            r = httpx.get(GDELT, params=params, timeout=60, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError:
            continue
        if r.status_code == 200 and r.text.lstrip().startswith("{"):
            try:
                return json.loads(r.text).get("articles", [])
            except json.JSONDecodeError:
                return []
    return []


def discover(queries: list[str] = QUERIES, end: str | None = None) -> list[dict]:
    seen, out = set(), []
    for q in queries:
        for a in gdelt_query(q, end=end):
            if a["url"] not in seen:
                seen.add(a["url"])
                a["query"] = q
                out.append(a)
    return out
