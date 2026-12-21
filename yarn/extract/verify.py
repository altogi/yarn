"""Deterministic checks on every extracted claim. A claim that fails one is dropped and logged."""

from __future__ import annotations

import re

QUOTE_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})
MAX_QUOTE = 350  # the prompt asks for 300; allow a little slack before rejecting

# Wording that licenses each strong status. Checked in the sentence(s) containing the quote.
STATUS_CUES = {
    "charged": r"charg|indict|complaint|prosecut|conspir|defendant|as alleged|alleges|accus|"
    r"counts?\b|superseding|unsealed|criminal case",
    "pleaded_guilty": r"plead|pled|guilty",
    "convicted": r"convict|found guilty|sentenc|verdict",
    "admitted": r"admit|acknowledg|confess|apolog|conced|regret|memo|told (staff|employees)|"
    r"wrote|said|says|statement|letter",
}

# Allowed entity types per predicate: (subject types, object types). None means any.
TYPE_RULES = {
    "EXECUTIVE_OF": ({"Person"}, {"Organization", "GovernmentBody"}),
    "BOARD_MEMBER_OF": ({"Person"}, {"Organization"}),
    "SUBSIDIARY_OF": ({"Organization"}, {"Organization"}),
    "PART_OF": ({"GovernmentBody"}, {"GovernmentBody"}),
    "CUSTOMER_OF": ({"Organization", "Person"}, {"Organization"}),
    "SUPPLIED": ({"Organization", "Person"}, None),
    "ACTED_FOR": ({"Person", "Organization"}, {"Organization", "Person", "GovernmentBody"}),
    "DIVERTED_TO": (None, {"Location", "Organization"}),
    "OPERATES_IN": ({"Organization"}, {"Location"}),
    "INVESTIGATED_BY": (None, {"GovernmentBody", "Organization"}),
    "CHARGED_IN": ({"Person", "Organization"}, {"LegalCase"}),
    "PLEADED_GUILTY_IN": ({"Person", "Organization"}, {"LegalCase"}),
    "ALLEGED_INTELLIGENCE_ASSET_OF": ({"Person"}, {"GovernmentBody", "Organization"}),
    "PERSONAL_RELATIONSHIP_WITH": ({"Person"}, {"Person"}),
}


# `charged` is also licensed when the chunk is about a charge and the claim is attributed to a
# prosecutorial source: DOJ press releases restate the indictment sentence by sentence.
CHARGE_CONTEXT = r"charg|indict|complaint|prosecut|superseding|defendant"
PROSECUTORIAL = r"justice|\bdoj\b|attorney|prosecut|\bfbi\b|indictment|complaint|court"


def status_licensed(claim: dict, chunk: str, span: tuple[int, int]) -> bool:
    status = claim["status"]
    if claim["polarity"] != "affirms" or status not in STATUS_CUES:
        return True
    if re.search(STATUS_CUES[status], sentence_window(chunk, *span), re.I):
        return True
    return (
        status == "charged"
        and re.search(CHARGE_CONTEXT, chunk, re.I) is not None
        and re.search(PROSECUTORIAL, claim.get("attributed_to") or "", re.I) is not None
    )


def normalise_with_map(s: str) -> tuple[str, list[int]]:
    """Collapse whitespace and unify quote marks; return the new string and, for every
    character in it, its index in the original."""
    out, idx = [], []
    prev_space = False
    for i, ch in enumerate(s.translate(QUOTE_MAP)):
        if ch.isspace():
            if prev_space:
                continue
            ch, prev_space = " ", True
        else:
            prev_space = False
        out.append(ch)
        idx.append(i)
    return "".join(out), idx


def locate_quote(quote: str, chunk: str) -> tuple[int, int] | None:
    """Character span of `quote` inside `chunk`, tolerant only to whitespace and quote marks."""
    q, _ = normalise_with_map(quote.strip())
    c, idx = normalise_with_map(chunk)
    if not q:
        return None
    pos = c.find(q)
    if pos < 0:
        return None
    return idx[pos], idx[pos + len(q) - 1] + 1


def sentence_window(chunk: str, start: int, end: int) -> str:
    """The sentence(s) containing [start, end), so cue words just before a quote count."""
    left = max(chunk.rfind(". ", 0, start), chunk.rfind("\n", 0, start), -1) + 1
    if re.search(r"[.!?][\"”’)]?\s*$", chunk[start:end]):
        right = end  # the quote already ends its sentence
    else:
        m = re.search(r"[.!?][\"”’)]?(\s|$)|\n", chunk[end:])
        right = end + m.end() if m else len(chunk)
    return chunk[left:right]


def verify_claim(claim: dict, entities: dict[str, str], chunk: str) -> tuple[dict | None, str | None]:
    """Return (claim with char offsets, None) if it passes, else (None, reason)."""
    subj, obj = claim["subject"], claim["object"]
    if subj not in entities:
        return None, "subject_not_in_entities"
    if obj not in entities:
        return None, "object_not_in_entities"
    if subj.strip().lower() == obj.strip().lower():
        return None, "self_loop"
    if len(claim["quote"]) > MAX_QUOTE:
        return None, "quote_too_long"
    span = locate_quote(claim["quote"], chunk)
    if span is None:
        return None, "quote_not_substring"
    if claim["polarity"] == "denies" and not claim.get("attributed_to"):
        return None, "denial_without_attribution"
    st, ot = TYPE_RULES[claim["predicate"]]
    if st is not None and entities[subj] not in st:
        return None, "subject_type_mismatch"
    if ot is not None and entities[obj] not in ot:
        return None, "object_type_mismatch"
    if not status_licensed(claim, chunk, span):
        return None, f"status_outruns_wording:{claim['status']}"
    out = dict(claim)
    out["char_start"], out["char_end"] = span
    out["quote"] = chunk[span[0] : span[1]]  # store the exact original text
    return out, None
