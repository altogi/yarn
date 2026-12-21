from yarn.extract.verify import locate_quote, sentence_window, verify_claim

CHUNK = (
    "Liaw, 71, is awaiting trial.\n\n“As alleged, Shao coordinated the shipment of Nvidia GPUs "
    "to China and used his companies as a front to conceal that server orders he placed were on "
    "behalf of Megaspeed,” said Attorney General Todd Blanche. Megaspeed   denies wrongdoing."
)
ENTS = {
    "Shao": "Person",
    "Megaspeed": "Organization",
    "China": "Location",
    "Todd Blanche": "Person",
    "indictment": "LegalCase",
}


def claim(**kw):
    base = {
        "subject": "Shao",
        "predicate": "ACTED_FOR",
        "object": "Megaspeed",
        "polarity": "affirms",
        "status": "charged",
        "attributed_to": None,
        "qualifier": None,
        "value": None,
        "event_date": None,
        "quote": "server orders he placed were on behalf of Megaspeed",
    }
    base.update(kw)
    return base


def test_locate_quote_tolerates_whitespace_and_quote_marks():
    span = locate_quote("Megaspeed denies wrongdoing.", CHUNK)
    assert span and CHUNK[span[0] : span[1]] == "Megaspeed   denies wrongdoing."
    span = locate_quote('"As alleged, Shao coordinated', CHUNK)
    assert CHUNK[span[0] : span[1]] == "“As alleged, Shao coordinated"
    assert locate_quote("Shao shipped H100s", CHUNK) is None


def test_charged_cue_found_in_surrounding_sentence():
    ok, reason = verify_claim(claim(), ENTS, CHUNK)
    assert reason is None and ok["quote"] in CHUNK
    assert "As alleged" in sentence_window(CHUNK, ok["char_start"], ok["char_end"])


def test_rejections():
    assert verify_claim(claim(subject="Sam Shao"), ENTS, CHUNK)[1] == "subject_not_in_entities"
    assert verify_claim(claim(quote="made up text"), ENTS, CHUNK)[1] == "quote_not_substring"
    assert verify_claim(claim(object="Shao"), ENTS, CHUNK)[1] == "self_loop"
    bad_status = claim(status="convicted")
    assert verify_claim(bad_status, ENTS, CHUNK)[1] == "status_outruns_wording:convicted"
    no_charge = claim(quote="Liaw, 71, is awaiting trial.", subject="Shao", object="Megaspeed")
    assert verify_claim(no_charge, ENTS, CHUNK)[1] == "status_outruns_wording:charged"
    denial = claim(polarity="denies", quote="Megaspeed denies wrongdoing.")
    assert verify_claim(denial, ENTS, CHUNK)[1] == "denial_without_attribution"
    typed = claim(predicate="CHARGED_IN", object="China")
    assert verify_claim(typed, ENTS, CHUNK)[1] == "object_type_mismatch"


def test_prosecutor_attribution_licenses_charged_in_charge_context():
    text = "The indictment was unsealed. Liaw, 71, is awaiting trial."
    c = claim(quote="Liaw, 71, is awaiting trial.", attributed_to="US Department of Justice")
    assert verify_claim(c, ENTS, text)[1] is None
    c = claim(quote="Liaw, 71, is awaiting trial.", attributed_to="Reuters")
    assert verify_claim(c, ENTS, text)[1] == "status_outruns_wording:charged"


def test_reported_needs_no_cue():
    ok, reason = verify_claim(claim(status="reported", quote="Liaw, 71, is awaiting trial."), ENTS, CHUNK)
    assert reason is None


# --- corpus acceptance (Phase 3): run after `pin extract` ---------------------------------
import json  # noqa: E402

import pytest  # noqa: E402

from yarn.extract.run import EXTRACTIONS  # noqa: E402
from yarn.ingest.pipeline import CHUNKS, TEXT_DIR, read_jsonl  # noqa: E402


@pytest.mark.skipif(not EXTRACTIONS.exists(), reason="run `pin extract` first")
def test_every_stored_quote_is_an_exact_substring():
    chunks = {c["id"]: c for c in read_jsonl(CHUNKS)}
    n = 0
    for row in read_jsonl(EXTRACTIONS):
        chunk = chunks[row["chunk_id"]]
        article_text = (TEXT_DIR / f"{row['article_id']}.txt").read_text()
        for c in row["claims"]:
            assert chunk["text"][c["char_start"] : c["char_end"]] == c["quote"]
            assert article_text[c["article_char_start"] : c["article_char_end"]] == c["quote"]
            n += 1
    assert n > 0, json.dumps(row)[:200]
