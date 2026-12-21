"""Tokeniser for BM25: lower-case, alphanumeric runs kept whole (H100, B200), small stoplist."""

from __future__ import annotations

import re
from functools import lru_cache

TOKEN = re.compile(r"[a-z0-9]+")

# Deliberately small: function words only. Words like "not", "no", "former" carry meaning here.
STOPWORDS = frozenset(
    """a an and are as at be been but by for from has have he her his i in into is it its
    of on or our she so than that the their them then there these they this to was we were
    what when where which who whom why will with would you your""".split()
)


@lru_cache(maxsize=1)
def _stemmer():
    import Stemmer  # PyStemmer

    return Stemmer.Stemmer("english")


def tokenize(text: str, stem: bool = False) -> list[str]:
    toks = [t for t in TOKEN.findall(text.lower()) if t not in STOPWORDS]
    if stem:
        toks = _stemmer().stemWords(toks)
    return toks
