"""A polite fetcher: robots.txt, one request per second per host, on-disk cache."""

from __future__ import annotations

import hashlib
import json
import time
import urllib.robotparser
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from yarn.config import RAW

USER_AGENT = "ProjectYarn/0.1 (local research prototype; polite crawler)"
HTML_DIR = RAW / "html"


@dataclass
class FetchResult:
    url: str
    final_url: str | None
    status: int | None
    content_type: str | None
    path: str | None  # cached body on disk
    error: str | None = None
    from_cache: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None and self.status == 200 and self.path is not None


class PoliteFetcher:
    def __init__(self, min_interval: float = 1.0, timeout: float = 30.0, max_retries: int = 2):
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.client = httpx.Client(follow_redirects=True, timeout=timeout, headers={"User-Agent": USER_AGENT})
        self._last: dict[str, float] = defaultdict(float)
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        HTML_DIR.mkdir(parents=True, exist_ok=True)

    # -- politeness -------------------------------------------------------
    def _wait(self, host: str) -> None:
        gap = self.min_interval - (time.time() - self._last[host])
        if gap > 0:
            time.sleep(gap)
        self._last[host] = time.time()

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                self._wait(parts.netloc)
                r = self.client.get(base + "/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                else:  # no robots.txt (or unreadable): everything allowed
                    rp.parse([])
                self._robots[base] = rp
            except httpx.HTTPError:
                self._robots[base] = None
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    # -- fetching -----------------------------------------------------------
    @staticmethod
    def cache_key(url: str) -> str:
        return hashlib.sha1(url.encode()).hexdigest()[:16]

    def fetch(self, url: str, use_cache: bool = True) -> FetchResult:
        key = self.cache_key(url)
        meta_path = HTML_DIR / f"{key}.json"
        if use_cache and meta_path.exists():
            meta = json.loads(meta_path.read_text())
            if meta.get("status") == 200:
                return FetchResult(**meta, from_cache=True)
        if not self.allowed(url):
            return FetchResult(url, None, None, None, None, error="robots.txt disallows")
        host = urlsplit(url).netloc
        last_err = None
        for attempt in range(self.max_retries + 1):
            self._wait(host)
            try:
                r = self.client.get(url)
            except httpx.HTTPError as e:
                last_err = f"{type(e).__name__}: {e}"
                continue
            if r.status_code == 429 and attempt < self.max_retries:
                retry_after = r.headers.get("retry-after", "")
                time.sleep(min(int(retry_after) if retry_after.isdigit() else 10 * (attempt + 1), 30))
                continue
            ctype = r.headers.get("content-type", "")
            body_path = None
            if r.status_code == 200:
                ext = "pdf" if "pdf" in ctype or r.content[:4] == b"%PDF" else "html"
                body_path = HTML_DIR / f"{key}.{ext}"
                body_path.write_bytes(r.content)
            res = FetchResult(
                url,
                str(r.url),
                r.status_code,
                ctype,
                str(body_path) if body_path else None,
                error=None if r.status_code == 200 else f"HTTP {r.status_code}",
            )
            meta_path.write_text(json.dumps({k: v for k, v in res.__dict__.items() if k != "from_cache"}))
            return res
        return FetchResult(url, None, None, None, None, error=last_err or "retries exhausted")
