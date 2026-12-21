"""Paragraph chunking with character offsets and one paragraph of overlap."""

from __future__ import annotations

import re
from dataclasses import dataclass

TOKEN_RE = re.compile(r"\w+|[^\w\s]")


def n_tokens(text: str) -> int:
    """A cheap stand-in for a BPE tokenizer: words and punctuation marks."""
    return len(TOKEN_RE.findall(text))


@dataclass
class Chunk:
    id: str
    article_id: str
    position: int
    char_start: int
    char_end: int
    text: str
    n_tokens: int


def paragraph_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every paragraph; paragraphs are separated by blank lines."""
    spans = []
    for m in re.finditer(r"[^\n]+(?:\n(?!\n)[^\n]+)*", text):
        spans.append((m.start(), m.end()))
    return spans


def _split_long(text: str, start: int, end: int, max_tokens: int) -> list[tuple[int, int]]:
    """Split one over-long paragraph greedily at sentence boundaries."""
    bounds = [start + m.end() for m in re.finditer(r"[.!?][\"”’)]?\s+", text[start:end])]
    bounds = [b for b in bounds if b < end] + [end]
    out, cur, last = [], start, start
    for b in bounds:
        if n_tokens(text[cur:b]) > max_tokens and last > cur:
            out.append((cur, last))
            cur = last
        last = b
    out.append((cur, end))
    trimmed = []
    for a, b in out:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if a < b:
            trimmed.append((a, b))
    return trimmed


def chunk_text(article_id: str, text: str, min_tokens: int = 250, max_tokens: int = 400) -> list[Chunk]:
    spans: list[tuple[int, int]] = []
    for a, b in paragraph_spans(text):
        if n_tokens(text[a:b]) > max_tokens:
            spans.extend(_split_long(text, a, b, max_tokens))
        else:
            spans.append((a, b))
    chunks: list[Chunk] = []
    i = 0
    while i < len(spans):
        j = i
        tokens = n_tokens(text[spans[i][0] : spans[i][1]])
        while j + 1 < len(spans) and tokens < min_tokens:
            nxt = n_tokens(text[spans[j + 1][0] : spans[j + 1][1]])
            if tokens + nxt > max_tokens:
                break
            tokens += nxt
            j += 1
        start, end = spans[i][0], spans[j][1]
        pos = len(chunks)
        chunks.append(
            Chunk(
                f"{article_id}_c{pos:03d}",
                article_id,
                pos,
                start,
                end,
                text[start:end],
                n_tokens(text[start:end]),
            )
        )
        if j + 1 >= len(spans):
            break
        # One paragraph of overlap: the next chunk starts with this chunk's last paragraph,
        # unless this chunk was a single paragraph (which would loop forever).
        i = j if j > i else j + 1
    return chunks
