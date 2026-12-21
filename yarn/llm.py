"""Thin wrapper over the Anthropic SDK that records every call's token usage by phase."""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from functools import lru_cache

import anthropic

from yarn.config import PROCESSED

USAGE_LOG = PROCESSED / "llm_usage.jsonl"
_lock = threading.Lock()


@lru_cache(maxsize=1)
def client() -> anthropic.Anthropic:
    # Per-request timeout of 3 minutes; streaming keeps long responses from stalling silently.
    return anthropic.Anthropic(max_retries=4, timeout=180.0)


def record(phase: str, purpose: str, model: str, usage, seconds: float) -> None:
    row = {
        "ts": time.time(),
        "phase": phase,
        "purpose": purpose,
        "model": model,
        "input": usage.input_tokens,
        "output": usage.output_tokens,
        "cache_read": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "cache_write": getattr(usage, "cache_creation_input_tokens", 0) or 0,
        "seconds": round(seconds, 2),
    }
    with _lock:
        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(USAGE_LOG, "a") as f:
            f.write(json.dumps(row) + "\n")


class CallTimeout(RuntimeError):
    pass


def _stream_once(deadline: float, kwargs: dict):
    """One streamed call. A watchdog closes the stream if it runs past `deadline` seconds:
    server keep-alive pings reset the HTTP read timeout, so a stalled generation would
    otherwise block forever."""
    with client().messages.stream(**kwargs) as stream:
        fired = threading.Event()

        def kill():
            fired.set()
            stream.close()

        timer = threading.Timer(deadline, kill)
        timer.daemon = True
        timer.start()
        try:
            return stream.get_final_message()
        except Exception as e:
            if fired.is_set():
                raise CallTimeout(f"no complete response after {deadline:.0f}s") from e
            raise
        finally:
            timer.cancel()


def create(phase: str, purpose: str, deadline: float = 150.0, attempts: int = 3, **kwargs):
    """Streamed messages call with a wall-clock deadline, retries and usage logging."""
    for attempt in range(1, attempts + 1):
        t0 = time.time()
        try:
            msg = _stream_once(deadline, kwargs)
        except CallTimeout:
            record_timeout(phase, purpose, kwargs["model"], time.time() - t0)
            if attempt == attempts:
                raise
            continue
        record(phase, purpose, kwargs["model"], msg.usage, time.time() - t0)
        return msg


def record_timeout(phase: str, purpose: str, model: str, seconds: float) -> None:
    with _lock, open(USAGE_LOG, "a") as f:
        f.write(
            json.dumps(
                {
                    "ts": time.time(),
                    "phase": phase,
                    "purpose": purpose,
                    "model": model,
                    "timeout": True,
                    "seconds": round(seconds, 2),
                }
            )
            + "\n"
        )


def usage_summary(phase: str | None = None) -> dict:
    tot: dict = defaultdict(lambda: defaultdict(float))
    if not USAGE_LOG.exists():
        return {}
    for line in open(USAGE_LOG):
        r = json.loads(line)
        if r.get("timeout"):
            tot[f"{r['phase']}/timeouts"]["calls"] += 1
            continue
        if phase and r["phase"] != phase:
            continue
        t = tot[f"{r['phase']}/{r['purpose']}/{r['model']}"]
        t["calls"] += 1
        for k in ("input", "output", "cache_read", "cache_write", "seconds"):
            t[k] += r[k]
    return {k: {kk: round(vv, 1) for kk, vv in v.items()} for k, v in tot.items()}
