"""Name normalisation for entity resolution (PROJECT_YARN.md §8.7)."""

from __future__ import annotations

import re

NICKNAME = re.compile(r"[“\"‘'][^“”\"‘’']{1,30}[”\"’']")  # Shuwei “Sam” Shao -> Shuwei Shao
POSSESSIVE = re.compile(r"(?<=\w)['’]s\b")
CORP_SUFFIXES = {"inc", "corp", "corporation", "co", "ltd", "limited", "pte", "sdn", "bhd", "llc", "plc"}
HONORIFICS = {"mr", "ms", "mrs", "dr", "rep", "sen", "pm", "president", "minister"}
PLACEHOLDER = re.compile(r"^(u s |us )?(manufacturer|company|broker|conglomerate|co conspirator|cc)( \d+)?$")


def normalise(name: str, etype: str | None = None) -> str:
    s = NICKNAME.sub(" ", name)
    s = POSSESSIVE.sub("", s)
    s = s.replace(".", "")  # U.S. -> US
    s = re.sub(r"[^\w\s]", " ", s.lower())
    toks = s.split()
    if toks and toks[0] == "the":
        toks = toks[1:]
    while len(toks) > 1 and toks[-1] in CORP_SUFFIXES:
        toks = toks[:-1]
    if etype == "Person":
        toks = [t for t in toks if t not in HONORIFICS]
    return " ".join(toks)


def is_placeholder(norm: str) -> bool:
    """Names the DOJ uses to avoid naming a party: Company-1, the U.S. Manufacturer, Broker-1."""
    return bool(PLACEHOLDER.match(norm))


def surname_tokens(norm: str) -> set[str]:
    toks = norm.split()
    return {toks[0], toks[-1]} if toks else set()
