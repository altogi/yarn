"""Turn raw HTML or PDF into clean paragraph text plus metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass

import trafilatura


@dataclass
class Cleaned:
    text: str
    title: str | None
    date: str | None  # YYYY-MM-DD if found


def normalise_paragraphs(paragraphs: list[str]) -> str:
    """One paragraph per block, blocks separated by a blank line, inner whitespace collapsed."""
    out = []
    for p in paragraphs:
        p = re.sub(r"\s+", " ", p).strip()
        if p:
            out.append(p)
    return "\n\n".join(out)


BOT_CHALLENGE = re.compile(r"bm-verify=|cf-chl-|captcha|Just a moment\.\.\.", re.I)


def is_bot_challenge(html: str) -> bool:
    """A bot-detection interstitial, not the page. We log these and never try to bypass them."""
    return len(html) < 20000 and bool(BOT_CHALLENGE.search(html))


def strip_edgar_envelope(html: str) -> str:
    """SEC EDGAR exhibits come wrapped in <DOCUMENT>...<TEXT> SGML; keep the HTML inside."""
    m = re.search(r"<TEXT>(.*?)(</TEXT>|$)", html, re.S)
    return m.group(1) if html.lstrip().startswith("<DOCUMENT>") and m else html


def _extract(html: str, url: str | None, **mode) -> str:
    return (
        trafilatura.extract(
            html, url=url, output_format="txt", include_comments=False, include_tables=False, **mode
        )
        or ""
    )


def clean_html(html: str, url: str | None = None, min_chars: int = 600) -> Cleaned:
    html = strip_edgar_envelope(html)
    text = _extract(html, url, favor_precision=True)
    if len(text) < min_chars:  # precision mode can drop everything on unusual layouts
        text = _extract(html, url, favor_recall=True) or text
    if len(text) < min_chars:
        text = trafilatura.html2txt(html) or text
    meta = trafilatura.extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    date = meta.date if meta else None
    return Cleaned(normalise_paragraphs(text.split("\n")), title, date)


def clean_pdf(path: str) -> Cleaned:
    from pypdf import PdfReader

    reader = PdfReader(path)
    raw = "\n".join((page.extract_text() or "") for page in reader.pages)
    # PDF text breaks lines mid-sentence. A paragraph ends at a blank line, or at a line
    # ending in sentence punctuation followed by a capitalised line.
    paras, cur = [], []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            if cur:
                paras.append(" ".join(cur))
                cur = []
            continue
        cur.append(line)
        if re.search(r"[.!?:\"”]$", line) and len(" ".join(cur)) > 200:
            paras.append(" ".join(cur))
            cur = []
    if cur:
        paras.append(" ".join(cur))
    title = (reader.metadata.title if reader.metadata else None) or None
    return Cleaned(normalise_paragraphs(paras), title, None)
