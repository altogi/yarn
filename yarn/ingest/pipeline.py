"""`pin ingest`: discover -> fetch -> clean -> dedupe -> chunk, writing JSONL under data/."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from yarn.config import PROCESSED, RAW
from yarn.ingest import sources as S
from yarn.ingest.chunk import chunk_text
from yarn.ingest.clean import clean_html, clean_pdf, is_bot_challenge
from yarn.ingest.dedupe import fold_syndicated
from yarn.ingest.fetch import PoliteFetcher

TEXT_DIR = RAW / "text"
ARTICLES = PROCESSED / "articles.jsonl"
CHUNKS = PROCESSED / "chunks.jsonl"
FAILURES = PROCESSED / "fetch_failures.jsonl"
SYNDICATION = PROCESSED / "syndication.jsonl"
MIN_CHARS = 600


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in open(path) if line.strip()]


def _title(page_title: str | None, s: S.Source) -> str | None:
    """Use the page title unless it is a placeholder (EDGAR exhibits are titled 'Document')."""
    if page_title and page_title.strip().lower() not in {"document", "untitled", "home"}:
        return page_title
    return s.title or s.note or s.outlet


def pick_date(seed_date: str | None, page_date: str | None) -> tuple[str | None, str]:
    """A full seed date wins; a partial one is refined by the page's own date if consistent."""
    if seed_date and len(seed_date) == 10:
        return seed_date, "seed"
    if seed_date and page_date and page_date.startswith(seed_date):
        return page_date, "page"
    if page_date and not seed_date:
        return page_date, "page"
    if seed_date:
        return (seed_date + "-01-01")[:10] if len(seed_date) == 4 else seed_date + "-01", "seed-partial"
    return None, "none"


_MONTHS = "January February March April May June July August September October November December".split()
_FULL_DATE = re.compile(r"\b(\d{1,2})\s+(" + "|".join(_MONTHS) + r")\s+(20\d\d)\b")


def refine_date(published: str | None, source: str, text: str) -> tuple[str | None, str]:
    """A month-only seed date ('2026-11' -> '2026-11-01') is refined by the first full date in the
    article's opening that falls in that month, e.g. a transcript headed '24 November 2026'."""
    if source != "seed-partial" or not published or len(published) < 7:
        return published, source
    for m in _FULL_DATE.finditer(text[:1500]):
        iso = f"{m.group(3)}-{_MONTHS.index(m.group(2)) + 1:02d}-{int(m.group(1)):02d}"
        if iso.startswith(published[:7]):
            return iso, "text"
    return published, source


def refine_stored_dates(log=print) -> int:
    """Apply refine_date to articles.jsonl in place (no refetch). Returns how many changed."""
    rows, n = read_jsonl(ARTICLES), 0
    for a in rows:
        path = TEXT_DIR / f"{a['id']}.txt"
        if a.get("paywalled") or not path.exists():
            continue
        new, src = refine_date(a.get("published_at"), a.get("date_source"), path.read_text())
        if new != a.get("published_at"):
            log(f"  {a['id']} {a['outlet']}: {a.get('published_at')} -> {new} ({src})")
            a["published_at"], a["date_source"], n = new, src, n + 1
    write_jsonl(ARTICLES, rows)
    return n


def gdelt_sources(allow, block) -> list[S.Source]:
    from yarn.ingest.discover import discover, relevant

    cache = PROCESSED / "gdelt_discovered.jsonl"
    old = read_jsonl(cache) if cache.exists() else []
    if cache.exists() and time.time() - cache.stat().st_mtime < 86400:
        found = old  # GDELT throttles hard; reuse today's results
    else:  # GDELT only searches a rolling window, so keep what earlier runs found
        fresh = discover()
        seen = {a["url"] for a in fresh}
        found = fresh + [a for a in old if a["url"] not in seen]
    keep = set(S.filter_discovered([a["url"] for a in found], allow, block))
    out = []
    for a in found:
        if a["url"] not in keep or not relevant(a.get("title")):
            continue
        d = a.get("seendate", "")
        day = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else None
        tier = "primary" if S.registrable_domain(a["url"]).endswith(".gov") else "other"
        out.append(
            S.Source(
                url=a["url"],
                outlet=a.get("domain") or S.registrable_domain(a["url"]),
                date=day,
                tier=tier,
                origin="gdelt",
                title=a.get("title"),
                note=f"GDELT query: {a['query']}",
            )
        )
    write_jsonl(PROCESSED / "gdelt_discovered.jsonl", found)
    return out


def ingest(discover: bool = False, log=print) -> dict:
    cfg = S.load_seed_file()
    allow, block = S.allow_block(cfg)
    srcs = S.seed_sources(cfg)
    if discover:
        g = gdelt_sources(allow, block)
        log(f"GDELT: {len(g)} allowlisted results")
        srcs += g
    # Drop exact duplicates by canonical URL (first occurrence wins: seeds before GDELT).
    by_canon: dict[str, S.Source] = {}
    for s in srcs:
        by_canon.setdefault(s.canonical_url, s)
    srcs = list(by_canon.values())
    log(f"{len(srcs)} unique source URLs")

    fetcher = PoliteFetcher()
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    articles, failures = [], []
    for s in srcs:
        if S.domain_matches(s.url, block):
            failures.append({"url": s.url, "reason": "blocked domain"})
            continue
        if s.paywalled:
            failures.append({"url": s.url, "reason": "paywalled: metadata only"})
            continue
        res = fetcher.fetch(s.url)
        if not res.ok:
            failures.append({"url": s.url, "outlet": s.outlet, "reason": res.error})
            log(f"  FAIL {res.error:<24} {s.url[:90]}")
            continue
        try:
            if res.path.endswith(".pdf"):
                c = clean_pdf(res.path)
            else:
                html = Path(res.path).read_text(errors="replace")
                if is_bot_challenge(html):
                    failures.append(
                        {"url": s.url, "outlet": s.outlet, "reason": "bot challenge (not bypassed)"}
                    )
                    log(f"  BOT  challenge page          {s.url[:90]}")
                    continue
                c = clean_html(html, res.final_url)
        except Exception as e:  # a bad page should not stop the run
            failures.append({"url": s.url, "outlet": s.outlet, "reason": f"clean error: {e}"})
            continue
        if len(c.text) < MIN_CHARS:
            failures.append(
                {
                    "url": s.url,
                    "outlet": s.outlet,
                    "reason": f"too short after cleaning ({len(c.text)} chars)",
                }
            )
            log(f"  SHORT {len(c.text):>5} chars       {s.url[:90]}")
            continue
        published, date_src = refine_date(*pick_date(s.date, c.date), c.text)
        (TEXT_DIR / f"{s.id}.txt").write_text(c.text)
        articles.append(
            {
                "id": s.id,
                "url": s.url,
                "canonical_url": s.canonical_url,
                "outlet": s.outlet,
                "title": _title(c.title, s),
                "published_at": published,
                "date_source": date_src,
                "summary": None,
                "paywalled": False,
                "tier": s.tier,
                "origin": s.origin,
                "note": s.note,
                "syndicated_from": None,
                "n_chars": len(c.text),
                "text": c.text,
            }
        )
        log(f"  ok   {len(c.text):>6} chars  {s.outlet[:22]:<22} {published}  {(c.title or '')[:50]}")

    # Paywalled outlets: metadata only, no text, no chunks.
    for p in S.paywalled_metadata(cfg):
        key = f"{p['outlet']}|{p.get('date')}|{p.get('title') or p.get('note')}"
        articles.append(
            {
                "id": "a_" + hashlib.sha1(key.encode()).hexdigest()[:12],
                "url": None,
                "canonical_url": None,
                "outlet": p["outlet"],
                "title": p.get("title") or p.get("note"),
                "published_at": str(p.get("date")),
                "date_source": "seed-partial",
                "summary": None,
                "paywalled": True,
                "tier": "major",
                "origin": "seed",
                "note": p.get("note"),
                "syndicated_from": None,
                "n_chars": 0,
                "text": "",
            }
        )

    with_text = [a for a in articles if a["text"]]
    decisions = fold_syndicated(with_text)
    write_jsonl(SYNDICATION, decisions)

    chunks = []
    for a in with_text:
        if a["syndicated_from"]:
            continue  # copies are kept as articles, but only originals are chunked
        chunks += [asdict(c) for c in chunk_text(a["id"], a["text"])]

    write_jsonl(ARTICLES, [{k: v for k, v in a.items() if k != "text"} for a in articles])
    write_jsonl(CHUNKS, chunks)
    write_jsonl(FAILURES, failures)
    stats = {
        "sources": len(srcs),
        "articles_with_text": len(with_text),
        "originals": sum(1 for a in with_text if not a["syndicated_from"]),
        "syndicated_copies": len(decisions),
        "paywalled_metadata": len(articles) - len(with_text),
        "failures": len(failures),
        "chunks": len(chunks),
        "failure_reasons": Counter(f["reason"].split(" (")[0] for f in failures),
        "by_tier": Counter(a["tier"] for a in with_text if not a["syndicated_from"]),
    }
    return stats
