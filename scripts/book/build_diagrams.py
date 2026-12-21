"""All chapter diagrams in one large landscape PDF, to keep open on a monitor while reading the book.

    uv run python scripts/book/build_diagrams.py        # writes docs/book/yarn-diagrams.pdf

One page per chapter: its title, what the chapter adds, and its diagram at full size
(left-to-right, as in the chapters). Red boxes are what that chapter adds.
"""

from __future__ import annotations

import html
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOK = ROOT / "docs" / "book"
HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
OUT = BOOK / "yarn-diagrams.pdf"

MERMAID = re.compile(r"```mermaid\n(.*?)```", re.S)
CSS = """
@page { size: 420mm 236mm; }
body { font-family: 'Avenir Next', 'Helvetica Neue', Arial, sans-serif; color: #111; margin: 0; }
section { break-after: page; height: 210mm; display: flex; flex-direction: column; }
section:last-child { break-after: auto; }
h1 { font-size: 26pt; color: #8b1a1a; margin: 0 0 2mm; }
h1 { border-bottom: 3px solid #8b1a1a; padding-bottom: 2mm; }
p { font-family: Charter, Georgia, serif; font-size: 13pt; line-height: 1.35; }
p { margin: 0 0 3mm; max-width: 340mm; }
p.key { font-family: inherit; font-size: 10pt; color: #444; margin: 2mm 0 0; }
p.key b { background: #ffb8b8; border: 2px solid #c00; padding: 0 2mm; font-weight: 500; }
.mermaid { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; }
.mermaid svg { width: 100% !important; max-width: 100% !important; height: 100% !important; }
code { font-family: Menlo, monospace; font-size: 0.85em; background: #f1ece2; padding: 0 0.2em; }
"""


def inline(md: str) -> str:
    s = html.escape(md)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*(?!\*)(.+?)\*", r"<em>\1</em>", s)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", s)


def _paras(body: str) -> list[str]:
    skip = ("!", "#", "|", "-", "```", "<")
    return [
        p.strip().replace("\n", " ")
        for p in body.split("\n\n")
        if p.strip() and not p.strip().startswith(skip)
    ]


def lead(text: str, start: int, end: int) -> str:
    """A caption: the paragraph before the diagram in its section, else the first one after it."""
    head = text.rfind("\n## ", 0, start)
    before = _paras(text[text.index("\n", head + 1) : start]) if head >= 0 else []
    nxt = text.find("\n## ", end)
    after = _paras(text[end : nxt if nxt >= 0 else len(text)])
    return (before[-1:] or after[:1] or [""])[0]


def chapter_map() -> dict[str, str]:
    """Chapter number -> the 'You learn' cell of the overview's chapter map (a fallback caption)."""
    rows = re.findall(r"^\| (\d\d) \|[^|]*\| ([^|]+) \|", (BOOK / "00-overview.md").read_text(), flags=re.M)
    return {n: learn.strip() for n, learn in rows}


def main() -> int:
    BUILD.mkdir(exist_ok=True)
    pages = []
    learn = chapter_map()
    for path in sorted(BOOK.glob("[0-9][0-9]-*.md")):
        text = path.read_text()
        title = text.splitlines()[0].lstrip("# ").strip()
        for m in MERMAID.finditer(text):
            src = (
                m.group(1)
                .replace("fill:#ffd7d7", "fill:#ffb8b8")
                .replace("stroke-width:2px", "stroke-width:3px")
            )
            caption = lead(text, m.start(), m.end()) or learn.get(path.name[:2], "")
            pages.append(
                f"<section><h1>{html.escape(title)}</h1><p>{inline(caption)}</p>"
                f'<div class="mermaid">{html.escape(src)}</div>'
                '<p class="key"><b>red</b> = added in this chapter</p></section>'
            )
    doc = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Project Yarn: the diagrams</title>'
        f"<style>{CSS}</style></head><body>{''.join(pages)}</body></html>"
    )
    out_html = BUILD / "diagrams.html"
    out_html.write_text(doc)
    subprocess.run(["node", str(HERE / "render.mjs"), str(out_html), str(OUT), "420mm", "236mm"], check=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({len(pages)} pages, {OUT.stat().st_size / 1e3:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
