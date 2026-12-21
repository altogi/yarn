"""Build docs/book into one PDF for a 10.3" colour e-ink reader (Boox Note Air).

    uv run python scripts/book/build_book.py            # writes docs/book/yarn-book.pdf

Pipeline: chapters (00-10, 99) -> one Markdown file (images resolved, Mermaid blocks kept as
<div class="mermaid">, links to other chapters made plain text) + a code tour appendix cut from the
real source with `ast` -> pandoc (GFM -> standalone HTML, TOC, syntax highlighting) -> Chromium via
Playwright (Mermaid rendered to SVG, then printed at 157 x 209 mm). Needs pandoc, `npm install` in
scripts/book, and the web app's Playwright browsers.
"""

from __future__ import annotations

import ast
import html
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOK = ROOT / "docs" / "book"
IMG = ROOT / "docs" / "img"
HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
OUT = BOOK / "yarn-book.pdf"

# (chapter, file, function or Class.method, what to look at)
TOUR = [
    ("01", "yarn/ingest/dedupe.py", "shingles", "Word 5-grams: the unit of near-duplicate detection."),
    (
        "01",
        "yarn/ingest/dedupe.py",
        "jaccard",
        "Overlap of two shingle sets; ≥ 0.6 within two days means syndicated.",
    ),
    (
        "01",
        "yarn/ingest/chunk.py",
        "chunk_text",
        "Paragraph-aware chunks of 250-400 tokens that keep exact character offsets.",
    ),
    ("02", "yarn/retrieval/bm25.py", "BM25.fit", "Document frequencies and lengths, computed once."),
    ("02", "yarn/retrieval/bm25.py", "BM25.idf", "Rare terms weigh more."),
    ("02", "yarn/retrieval/bm25.py", "BM25.scores", "The BM25 formula, vectorised over all chunks."),
    (
        "03",
        "yarn/extract/run.py",
        "cache_key",
        "Extraction is cached by chunk text + prompt version + model: reruns are free.",
    ),
    (
        "03",
        "yarn/extract/verify.py",
        "locate_quote",
        "Every quote must be found verbatim (after normalising quotes and spaces) in its chunk.",
    ),
    (
        "03",
        "yarn/extract/verify.py",
        "status_licensed",
        "A status needs words that license it: no 'charged' without a charging verb.",
    ),
    (
        "04",
        "yarn/resolve/resolve.py",
        "UnionFind.union",
        "Entity resolution merges clusters with a union-find.",
    ),
    (
        "04",
        "yarn/resolve/resolve.py",
        "Resolver._blocked",
        "Rules that forbid a merge, however similar the names (Alice Huang ≠ Jensen Huang).",
    ),
    (
        "04",
        "yarn/graph/claims.py",
        "derive",
        "Status, sources, disputes and YARN edges derived from evidence, as of any date.",
    ),
    (
        "05",
        "yarn/retrieval/fuse.py",
        "rrf",
        "Reciprocal rank fusion: ranks, not scores, so BM25 and cosine can be combined.",
    ),
    (
        "05",
        "yarn/retrieval/graph_expand.py",
        "link_entities",
        "Entity linking: the longest alias match wins.",
    ),
    ("05", "yarn/evaluation/metrics.py", "ndcg_at", "nDCG@10 with graded relevance."),
    (
        "07",
        "yarn/answer/context.py",
        "claim_line",
        "How one claim is shown to the model: status, sources, attribution, disputes.",
    ),
    (
        "07",
        "yarn/answer/ask.py",
        "finish",
        "After the model answers: map citations back to claims, passages and threads.",
    ),
    (
        "08",
        "yarn/agent/tools.py",
        "cypher_read",
        "Free-form Cypher, read-only three ways: regex, read transaction, LIMIT + timeout.",
    ),
    (
        "08",
        "yarn/agent/loop.py",
        "cited_sentences",
        "Which ids each sentence cites, including lead-ins that borrow the next citation.",
    ),
    (
        "08",
        "yarn/agent/loop.py",
        "_prune",
        "Remove unsupported sentences, and the lead-ins that leaned on them.",
    ),
    ("10", "yarn/graph/communities.py", "entity_graph", "YARN threads collapsed to weighted entity pairs."),
    ("10", "yarn/graph/communities.py", "detect", "Leiden, with a fixed seed and an optional resolution."),
    (
        "10",
        "yarn/answer/global_ask.py",
        "map_community",
        "The map step: one community's points, with ids it doesn't own filtered out.",
    ),
]

CHAPTER_LINK = re.compile(r"\[([^\]]+)\]\((?!https?:)[^)]*?\.md(?:#[^)]*)?\)")
REPO_LINK = re.compile(r"\[([^\]]+)\]\((?!https?:)(?!/)(?:\.\./)+[^)]*\)")
MERMAID = re.compile(r"```mermaid\n(.*?)```", re.S)
IMAGE = re.compile(r"!\[([^\]]*)\]\(\.\./img/([^)]+)\)")


def source_of(path: str, qualname: str) -> tuple[str, int]:
    text = (ROOT / path).read_text()
    tree = ast.parse(text)
    parts = qualname.split(".")
    nodes = tree.body
    node = None
    for part in parts:
        node = next(
            n
            for n in nodes
            if isinstance(n, ast.FunctionDef | ast.ClassDef | ast.AsyncFunctionDef) and n.name == part
        )
        nodes = node.body
    start = (node.decorator_list[0].lineno if node.decorator_list else node.lineno) - 1
    lines = text.splitlines()[start : node.end_lineno]
    indent = len(lines[0]) - len(lines[0].lstrip())
    return "\n".join(ln[indent:] for ln in lines), start + 1


def _portrait(src: str) -> str:
    """Wide left-to-right diagrams become unreadably small on a portrait page: lay them out top-down."""
    src = re.sub(r"^(\s*)(flowchart|graph) LR\b", r"\1\2 TB", src, flags=re.M)
    return re.sub(r"^(\s*)(subgraph\b.*)$", r"\1\2\n\1  direction TB", src, flags=re.M)


def chapter_md(path: Path) -> str:
    s = path.read_text()
    s = MERMAID.sub(
        lambda m: (
            '\n<div class="mermaid">\n'
            + html.escape(
                _portrait(m.group(1))
                .replace("fill:#ffd7d7", "fill:#ffb8b8")
                .replace("stroke-width:2px", "stroke-width:3px")
            )
            + "</div>\n"
        ),
        s,
    )
    s = IMAGE.sub(lambda m: f"![{m.group(1)}]({(IMG / m.group(2)).as_posix()})", s)
    s = CHAPTER_LINK.sub(r"\1", s)
    s = REPO_LINK.sub(r"\1", s)
    return s.strip() + "\n"


def tour_md() -> str:
    titles = {
        p.name[:2]: p.read_text().splitlines()[0].lstrip("# ").strip() for p in BOOK.glob("[0-9][0-9]-*.md")
    }
    out = [
        "# Appendix · A code tour",
        "",
        "The functions the chapters lean on, cut from the repository as it stands at the end of the build "
        "(by `scripts/book/build_book.py`, with Python's `ast`, so they can't drift from the code). "
        "Read them next to the chapter named in each heading.",
        "",
    ]
    current = None
    for ch, path, name, why in TOUR:
        if ch != current:
            out += [f"## {titles.get(ch, ch)}", ""]
            current = ch
        code, line = source_of(path, name)
        out += [
            f"### `{name}`",
            "",
            f'<p class="tour-meta">{path}:{line}</p>',
            "",
            why,
            "",
            "```python",
            code,
            "```",
            "",
        ]
    return "\n".join(out)


def cover_html() -> str:
    """Inserted after pandoc's title block (pandoc puts the TOC before any body content)."""
    return (
        f'<div class="cover-img"><img src="{(IMG / "board-overview.png").as_posix()}" '
        'alt="The Yarn pinboard"></div>'
        '<p class="cover-note">Built phase by phase with Claude Code: a corpus, a claim graph, hybrid and '
        "graph-aware retrieval, cited answers, an investigator agent and community summaries, "
        "each chapter with its real numbers, its failures and an interview drill.</p>"
    )


def main() -> int:
    BUILD.mkdir(exist_ok=True)
    chapters = sorted(BOOK.glob("[0-9][0-9]-*.md"))
    parts = [chapter_md(p) for p in chapters] + [tour_md()]
    md = BUILD / "book.md"
    md.write_text("\n\n".join(parts))
    html_out = BUILD / "book.html"
    subprocess.run(
        [
            "pandoc",
            str(md),
            "-f",
            "gfm+implicit_figures",
            "-t",
            "html5",
            "-s",
            "--toc",
            "--toc-depth=2",
            "--highlight-style=tango",
            "--metadata",
            "title=Project Yarn",
            "--metadata",
            "subtitle=Reading a news story as an investigator's knowledge graph",
            "--metadata",
            f"date={date.today():%d %B %Y}",
            "--metadata",
            "lang=en",
            "--css",
            str(HERE / "book.css"),
            "-o",
            str(html_out),
        ],
        check=True,
    )
    # pandoc's default stylesheet caps the page width and adds margins meant for screens: drop it
    h = html_out.read_text()
    h = re.sub(r"<style>\s*html \{.*?</style>", "", h, count=1, flags=re.S)
    h = h.replace("</header>", "</header>\n" + cover_html(), 1)
    html_out.write_text(h)
    subprocess.run(["node", str(HERE / "render.mjs"), str(html_out), str(OUT)], check=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
