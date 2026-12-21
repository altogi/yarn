import pytest

from yarn.cli import build_parser, main


def test_help_lists_all_commands(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    cmds = ["ingest", "extract", "resolve", "load", "search", "ask", "investigate", "label", "eval"]
    for cmd in cmds:
        assert cmd in out


def test_search_parses_modes():
    a = build_parser().parse_args(["search", "Megaspeed", "--mode", "bm25", "--debug"])
    assert a.mode == "bm25" and a.debug and a.q == "Megaspeed"


@pytest.mark.neo4j
def test_neo4j_answers(neo4j_up):
    assert neo4j_up
