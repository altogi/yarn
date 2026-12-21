"""Seed sources, URL canonicalisation and the domain allow/block lists."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import yaml

from yarn.config import FIXTURES

PAYWALLED_DOMAINS = {"nytimes.com", "ft.com", "bloomberg.com", "wsj.com"}

# Query parameters that only track the click, never change the page.
TRACKING_PARAMS = re.compile(
    r"^(utm_.*|fbclid|gclid|mc_cid|mc_eid|ref|ref_src|cmpid|pgtype|outputtype|amp|"
    r"guccounter|guce_referrer.*|sr_share|taid|ito|smid)$",
    re.I,
)


@dataclass
class Source:
    url: str
    outlet: str
    date: str | None = None  # "YYYY", "YYYY-MM" or "YYYY-MM-DD"
    tier: str = "other"
    note: str | None = None
    origin: str = "seed"  # seed | extra | gdelt
    title: str | None = None
    paywalled: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def canonical_url(self) -> str:
        return canonical_url(self.url)

    @property
    def id(self) -> str:
        return article_id(self.canonical_url)


def article_id(canonical: str) -> str:
    return "a_" + hashlib.sha1(canonical.encode()).hexdigest()[:12]


def canonical_url(url: str) -> str:
    """Lower-case scheme and host, drop www., tracking params, fragments and AMP suffixes."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("amp."):
        host = host[4:]
    path = parts.path
    # AMP variants: /amp, /amp/, .amp, /amp/ as a path segment (nst.com.my/amp/...)
    path = re.sub(r"/amp/?$", "/", path)
    path = re.sub(r"\.amp(\.html)?$", r"\1", path)
    path = re.sub(r"^/amp/", "/", path)
    path = path.rstrip("/") or "/"
    query = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)
    ]
    return urlunsplit(("https", host, path, urlencode(query), ""))


def registrable_domain(url: str) -> str:
    host = urlsplit(url).netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def domain_matches(url: str, domains: list[str]) -> bool:
    host = registrable_domain(url)
    return any(host == d or host.endswith("." + d) for d in domains)


def _date_str(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def load_seed_file(path=FIXTURES.parent / "seed_sources.yaml") -> dict:
    return yaml.safe_load(open(path))


def seed_sources(cfg: dict | None = None) -> list[Source]:
    cfg = cfg or load_seed_file()
    out: list[Source] = []
    for origin, key in (("seed", "sources"), ("extra", "extra_sources")):
        for s in cfg.get(key) or []:
            src = Source(
                url=s["url"],
                outlet=s["outlet"],
                date=_date_str(s.get("date")),
                tier=s.get("tier", "other"),
                note=s.get("note"),
                origin=origin,
            )
            src.paywalled = domain_matches(src.url, list(PAYWALLED_DOMAINS))
            out.append(src)
    return out


def paywalled_metadata(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_seed_file()
    return list(cfg.get("paywalled_metadata_only") or [])


def allow_block(cfg: dict | None = None) -> tuple[list[str], list[str]]:
    cfg = cfg or load_seed_file()
    d = cfg.get("domains") or {}
    allow = list(d.get("allow") or []) + list(cfg.get("extra_allow") or [])
    return allow, list(d.get("block") or []) + list(cfg.get("extra_block") or [])


def filter_discovered(urls: list[str], allow: list[str], block: list[str]) -> list[str]:
    """Keep a discovered URL only if its domain is allowed and not blocked."""
    return [u for u in urls if domain_matches(u, allow) and not domain_matches(u, block)]
