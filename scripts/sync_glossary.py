"""Rebuild the glossary in docs/book/00-overview.md from every chapter's "Glossary additions"."""

import re
from pathlib import Path

BOOK = Path(__file__).resolve().parent.parent / "docs" / "book"
OVERVIEW = BOOK / "00-overview.md"
HEADER = "| Term | Meaning | First used |\n|---|---|---|\n"


def rows_from(text: str) -> list[str]:
    m = re.search(r"## Glossary(?: additions)?\n+\| Term.*?\n\|[-| ]+\|\n((?:\|.*\|\n?)+)", text)
    return [r for r in (m.group(1).splitlines() if m else []) if r.strip()]


def main() -> None:
    overview = OVERVIEW.read_text()
    rows = rows_from(overview)
    seen = {r.split("|")[1].strip().lower() for r in rows}
    for ch in sorted(BOOK.glob("[0-9][0-9]-*.md")):
        if ch == OVERVIEW:
            continue
        for r in rows_from(ch.read_text()):
            key = r.split("|")[1].strip().lower()
            if key not in seen:
                seen.add(key)
                rows.append(r)
    rows.sort(key=lambda r: r.split("|")[1].strip().lower())
    new = "## Glossary\n\n" + HEADER + "\n".join(rows) + "\n"
    overview = re.sub(r"## Glossary\n.*\Z", new, overview, flags=re.S)
    OVERVIEW.write_text(overview)
    print(f"glossary: {len(rows)} terms")


if __name__ == "__main__":
    main()
