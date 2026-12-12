"""A deliberately slow HTTP client.

Rules it enforces:
- one connection (keep-alive), one request at a time;
- at least ``min_interval`` seconds between request starts;
- after a request that took t seconds, at least ``LATENCY_FACTOR`` x t seconds of
  idle time before the next one, so a slow server gets more air;
- conditional requests (If-None-Match / If-Modified-Since) whenever validators exist;
- Retry-After is honoured; other failures back off exponentially;
- a run stops on its own after too many failures in a row.
"""

from __future__ import annotations

import email.utils
import logging
import random
import time
import urllib.robotparser
from collections import Counter
from dataclasses import dataclass

import httpx

from .config import LATENCY_FACTOR

log = logging.getLogger(__name__)


class FetchError(RuntimeError):
    """One URL failed after all retries."""


class ServerTrouble(RuntimeError):
    """Too many consecutive failures: stop the run and leave the server alone."""


@dataclass
class Fetched:
    url: str
    status: int
    content: bytes
    etag: str | None
    last_modified: str | None
    content_type: str | None
    elapsed: float
    length: int | None = None  # Content-Length (the full size for HEAD)
    ranges: bool = False  # the server announced Accept-Ranges: bytes
    content_range: str | None = None  # Content-Range of a 206 answer


def _retry_after(resp: httpx.Response | None) -> float | None:
    if resp is None:
        return None
    value = resp.headers.get("retry-after")
    if not value:
        return None
    if value.strip().isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


class PoliteClient:
    def __init__(
        self,
        user_agent: str,
        min_interval: float = 1.0,
        timeout: float = 60.0,
        max_retries: int = 4,
        max_failures_in_row: int = 8,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.max_failures_in_row = max_failures_in_row
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self._next_at = 0.0
        self._failures_in_row = 0
        self.requests = 0
        self.bytes = 0
        self.status_counts: Counter[int] = Counter()

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _wait_turn(self) -> None:
        delay = self._next_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def fetch(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        head: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> Fetched:
        headers = dict(extra_headers or {})
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        attempt = 0
        while True:
            self._wait_turn()
            started = time.monotonic()
            resp: httpx.Response | None = None
            error: Exception | None = None
            try:
                resp = self._client.request("HEAD" if head else "GET", url, headers=headers)
            except httpx.HTTPError as exc:
                error = exc
            ended = time.monotonic()
            elapsed = ended - started
            self.requests += 1
            jitter = random.uniform(1.0, 1.2)
            self._next_at = max(started + self.min_interval * jitter, ended + elapsed * LATENCY_FACTOR * jitter)

            if resp is not None:
                self.status_counts[resp.status_code] += 1
            if resp is not None and resp.status_code < 500 and resp.status_code != 429:
                self._failures_in_row = 0
                self.bytes += len(resp.content)
                length = resp.headers.get("content-length")
                return Fetched(
                    url=str(resp.url),
                    status=resp.status_code,
                    content=resp.content,
                    etag=resp.headers.get("etag"),
                    last_modified=resp.headers.get("last-modified"),
                    content_type=resp.headers.get("content-type"),
                    elapsed=elapsed,
                    length=int(length) if length and length.isdigit() else None,
                    ranges=resp.headers.get("accept-ranges", "").lower() == "bytes",
                    content_range=resp.headers.get("content-range"),
                )

            self._failures_in_row += 1
            reason = repr(error) if error else f"HTTP {resp.status_code}"  # type: ignore[union-attr]
            if self._failures_in_row >= self.max_failures_in_row:
                raise ServerTrouble(f"{self._failures_in_row} failures in a row, last {reason} on {url}")
            if attempt >= self.max_retries:
                raise FetchError(f"{url}: {reason}")
            wait = _retry_after(resp)
            if wait is None:
                wait = min(300.0, 5.0 * 2**attempt)
            wait = min(wait, 900.0)
            log.warning("retry %s in %.0fs (%s)", url, wait, reason)
            self._next_at = time.monotonic() + wait
            attempt += 1

    def robots(self, base: str) -> urllib.robotparser.RobotFileParser:
        """Read robots.txt of ``base``; a missing file allows everything."""
        rp = urllib.robotparser.RobotFileParser()
        res = self.fetch(base.rstrip("/") + "/robots.txt")
        if res.status == 200:
            rp.parse(res.content.decode("utf-8", "replace").splitlines())
        else:
            rp.parse([])
        return rp
