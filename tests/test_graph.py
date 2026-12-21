import subprocess
import sys

import pytest

from yarn.graph.claims import claim_id, parse_amount
from yarn.resolve.names import is_placeholder, normalise
from yarn.resolve.resolve import Cluster, Resolver, UnionFind


def test_normalise_names():
    assert normalise("Shuwei “Sam” Shao", "Person") == "shuwei shao"
    assert normalise('Yih-Shyan "Wally" Liaw', "Person") == "yih shyan liaw"
    assert normalise("Megaspeed International Pte. Ltd.") == "megaspeed international"
    assert normalise("Speedmatrix Sdn Bhd") == "speedmatrix"
    assert normalise("the U.S. Manufacturer") == "us manufacturer"
    assert normalise("People’s Republic of China") == normalise("People's Republic of China")
    assert normalise("PM Wong", "Person") == "wong"


def test_placeholders():
    assert is_placeholder("us manufacturer") and is_placeholder("company 1") and is_placeholder("broker 1")
    assert not is_placeholder("super micro computer")


def test_amounts():
    assert parse_amount("about $4.8bn") == parse_amount("more than $4.8bn") == 4.8e9
    assert parse_amount("at least US$4.6 billion (S$5.9 billion)") == 4.6e9
    assert parse_amount("largest customer in south-east asia") is None
    assert parse_amount("ceo and president") is None


def test_claim_id_is_content_hash():
    base = claim_id("e1", "CUSTOMER_OF", "e2", None, None)
    assert base == claim_id("e1", "CUSTOMER_OF", "e2", None, None)
    assert claim_id("e1", "CUSTOMER_OF", "e2", None, "$4.8bn") != base


def test_union_find():
    uf = UnionFind()
    uf.union("a", "b")
    uf.union("c", "b")
    assert uf.find("a") == uf.find("c") != uf.find("d")


def _cluster(name, etype="Person", canonical=None, never=()):
    c = Cluster(f"{etype}:{name}", etype)
    c.names[name] = 1
    c.canonical = canonical
    c.never = set(never)
    return c


def test_merge_blocks():
    r = Resolver([])
    jensen = _cluster("Jensen Huang", canonical="Jensen Huang", never=["Alice Huang"])
    alice = _cluster("Alice Huang", canonical="Alice Huang", never=["Jensen Huang"])
    assert r._blocked(jensen, alice)  # two alias-file entries are distinct entities
    assert r._blocked(_cluster("Alice Huang"), jensen) == "never_merge_with"
    assert r._blocked(_cluster("Shuwei Shao"), _cluster("Shiwei Yang")) is None  # different surnames...
    assert r._blocked(_cluster("Tim Chang"), _cluster("Ruei-Tsang Chang")) == "share only a surname"
    org = _cluster("Super Micro Computer", "Organization", canonical="Super Micro Computer")
    assert r._blocked(_cluster("the U.S. Manufacturer", "Organization"), org) in ("placeholder",)


@pytest.mark.neo4j
def test_expected_board_acceptance(neo4j_up):
    """Phase 4 acceptance: run after `pin extract`, `pin resolve`, `pin load`."""
    res = subprocess.run([sys.executable, "scripts/check_board.py"], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout[-2000:]
