"""A deliberately slow HTTP client.

Rules it enforces:
- one connection (keep-alive), one request at a time;
- at least ``min_interval`` seconds between request starts;
- after a request that took t seconds, at least ``LATENCY_FACTOR`` x t seconds of
  idle time before the next one, so a slow server gets more air;
- conditional requests (If-None-Match / If-Modified-Since) whenever validators exist;
- the robots.txt of a host is read before the first request to it, and its
  Disallow, Crawl-delay and Request-rate rules are obeyed. A robots.txt that
  answers 4xx allows everything; one that answers 5xx or cannot be reached
  closes the host for the run (RFC 9309);
- redirects are followed one paced request at a time, at most five, and only
  to ``hosts`` when that is given; any other redirect is handed back as it is;
- Retry-After is honoured; other failures back off exponentially;
- no wait is endless: connecting, sending and every read give up after
  ``timeout`` seconds, and a body that comes at less than ``low_speed`` bytes a
  second over any ``low_speed_time`` seconds, takes more than ``max_time``
  seconds in all, or grows past ``max_body`` bytes, is dropped at once
  (Abandoned) and not asked for again in this run;
- per host, a run stops after too many failures in a row (5xx, 429, network
  errors, dropped bodies), or after a few refusals (401, 403, 451) with no
  success between.
"""

from __future__ import annotations

import email.utils
import logging
import random
import time
import urllib.robotparser
from collections import Counter, deque
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from .config import LATENCY_FACTOR

log = logging.getLogger(__name__)

REDIRECTS = (301, 302, 303, 307, 308)
REFUSALS = (401, 403, 451)
MAX_REDIRECTS = 5
# A body is dropped when it comes slower than LOW_SPEED bytes a second over any
# LOW_SPEED_TIME seconds (as curl --speed-limit 1024 --speed-time 30), when the
# request takes more than MAX_TIME seconds in all, or when it grows past MAX_BODY
# bytes. The largest file the crawl reads whole is about 3 MB.
LOW_SPEED = 1024
LOW_SPEED_TIME = 30.0
MAX_TIME = 600.0
MAX_BODY = 64 * 2**20


class FetchError(RuntimeError):
    """One URL failed after all retries."""


class Abandoned(FetchError):
    """A body came too slowly for too long, or grew too large: dropped, and not retried in this run."""


class ServerTrouble(RuntimeError):
    """A host failed too often in a row: stop asking it for the rest of the run."""

    def __init__(self, host: str, message: str) -> None:
        super().__init__(message)
        self.host = host


class Refused(ServerTrouble):
    """The host refused several requests in a row (401, 403, 451): we may be blocked."""


class RobotsUnavailable(ServerTrouble):
    """robots.txt answered 5xx or could not be reached: the whole host is off limits."""


class Disallowed(RuntimeError):
    """robots.txt does not allow this URL. No request was sent."""


@dataclass
class Fetched:
    url: str  # where the answer came from, after redirects
    status: int
    content: bytes
    etag: str | None
    last_modified: str | None
    content_type: str | None
    elapsed: float
    length: int | None = None  # Content-Length (the full size for HEAD)
    ranges: bool = False  # the server announced Accept-Ranges: bytes
    content_range: str | None = None  # Content-Range of a 206 answer
    location: str | None = None  # Location of a redirect that was not followed
    redirects: int = 0  # redirects followed to get here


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


def _host(url: str) -> str:
    return urlsplit(url).hostname or ""


class PoliteClient:
    def __init__(
        self,
        user_agent: str,
        min_interval: float = 1.0,
        timeout: float = 30.0,
        low_speed: float = LOW_SPEED,
        low_speed_time: float = LOW_SPEED_TIME,
        max_time: float = MAX_TIME,
        max_body: int = MAX_BODY,
        max_retries: int = 4,
        max_failures_in_row: int = 8,
        max_refusals_in_row: int = 3,
        hosts: Iterable[str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.min_interval = min_interval
        self.low_speed = low_speed
        self.low_speed_time = low_speed_time
        self.max_time = max_time
        self.max_body = max_body
        self.max_retries = max_retries
        self.max_failures_in_row = max_failures_in_row
        self.max_refusals_in_row = max_refusals_in_row
        self.hosts = frozenset(hosts) if hosts is not None else None
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
            timeout=timeout,
            follow_redirects=False,  # followed one paced request at a time, see fetch()
            transport=transport,
        )
        self._next_at = 0.0
        self._failures: Counter[str] = Counter()  # per host
        self._refusals: Counter[str] = Counter()  # per host
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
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

    # -- robots.txt ---------------------------------------------------------------
    def rules(self, url: str) -> urllib.robotparser.RobotFileParser:
        """The robots.txt rules for the host of ``url``, read once per run."""
        parts = urlsplit(url)
        site = f"{parts.scheme}://{parts.netloc}"
        rp = self._robots.get(site)
        if rp is not None:
            return rp
        try:
            res = self._follow(site + "/robots.txt", {}, head=False, check_robots=False, any_host=True)
        except FetchError as exc:
            raise RobotsUnavailable(parts.hostname or "", f"robots.txt of {site} unreadable: {exc}") from exc
        rp = urllib.robotparser.RobotFileParser(site + "/robots.txt")
        if res.status == 200:
            rp.parse(res.content.decode("utf-8", "replace").splitlines())
        else:  # 4xx, or a redirect left over: there are no rules
            rp.parse([])
        delay = rp.crawl_delay(self.user_agent)
        rate = rp.request_rate(self.user_agent)
        wait = max(float(delay or 0), rate.seconds / rate.requests if rate and rate.requests else 0.0)
        if wait > self.min_interval:
            log.warning("robots.txt of %s asks for %.1f s between requests", site, wait)
            self.min_interval = wait
        self._robots[site] = rp
        return rp

    def allowed(self, url: str) -> bool:
        return self.rules(url).can_fetch(self.user_agent, url)

    # -- requests -------------------------------------------------------------------
    def fetch(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        head: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> Fetched:
        """One resource, after robots.txt allows it. Raises Disallowed when it does not."""
        headers = dict(extra_headers or {})
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        return self._follow(url, headers, head=head, check_robots=True, any_host=False)

    def _follow(self, url: str, headers: dict[str, str], *, head: bool, check_robots: bool, any_host: bool) -> Fetched:
        res = None
        for hops in range(MAX_REDIRECTS + 1):
            if check_robots and not self.allowed(url):
                raise Disallowed(url)
            res = self._request(url, headers, head)
            res.redirects = hops
            if res.status not in REDIRECTS or not res.location:
                res.location = None
                return res
            target = urljoin(url, res.location)
            if not any_host and self.hosts is not None and _host(target) not in self.hosts:
                log.warning("not following %s to another site: %s", url, target)
                return res
            url = target
        assert res is not None
        return res  # too many redirects: the caller gets the last one, with its Location

    def _read(self, resp: httpx.Response, url: str, started: float) -> bytes:
        """The body of a streamed response, or Abandoned when it comes too slowly or grows too large."""
        parts: list[bytes] = []
        got = 0
        marks = deque([(time.monotonic(), 0)])  # (when, bytes so far); the first is the newest one old enough
        for part in resp.iter_bytes():
            got += len(part)
            if got > self.max_body:
                raise Abandoned(f"{url}: more than {self.max_body} bytes")
            parts.append(part)
            now = time.monotonic()
            if now - started > self.max_time:
                raise Abandoned(f"{url}: still coming after {now - started:.0f} s, {got} bytes so far")
            marks.append((now, got))
            while len(marks) > 1 and now - marks[1][0] >= self.low_speed_time:
                marks.popleft()
            since, then = marks[0]
            if now - since >= self.low_speed_time and got - then < self.low_speed * (now - since):
                raise Abandoned(f"{url}: {got - then} bytes in the last {now - since:.0f} s, "
                                f"less than {self.low_speed:.0f} bytes a second")
        return b"".join(parts)

    def _request(self, url: str, headers: dict[str, str], head: bool) -> Fetched:
        """One URL, without following redirects; retried while the server is in trouble."""
        host = _host(url)
        attempt = 0
        while True:
            self._wait_turn()
            started = time.monotonic()
            resp: httpx.Response | None = None
            content = b""
            error: Exception | None = None
            try:
                with self._client.stream("HEAD" if head else "GET", url, headers=headers) as streamed:
                    content = self._read(streamed, url, started)  # an early end closes the connection
                    resp = streamed
            except (httpx.HTTPError, Abandoned) as exc:
                error = exc
            ended = time.monotonic()
            elapsed = ended - started
            self.requests += 1
            jitter = random.uniform(1.0, 1.2)
            self._next_at = max(started + self.min_interval * jitter, ended + elapsed * LATENCY_FACTOR * jitter)

            if resp is not None:
                self.status_counts[resp.status_code] += 1
            if resp is not None and resp.status_code < 500 and resp.status_code != 429:
                self._failures[host] = 0
                if resp.status_code in REFUSALS:
                    self._refusals[host] += 1
                    if self._refusals[host] >= self.max_refusals_in_row:
                        raise Refused(host, f"{host} refused {self._refusals[host]} requests in a row, "
                                            f"last HTTP {resp.status_code} on {url}")
                elif resp.status_code < 400:
                    self._refusals[host] = 0
                self.bytes += len(content)
                length = resp.headers.get("content-length")
                return Fetched(
                    url=str(resp.url),
                    status=resp.status_code,
                    content=content,
                    etag=resp.headers.get("etag"),
                    last_modified=resp.headers.get("last-modified"),
                    content_type=resp.headers.get("content-type"),
                    elapsed=elapsed,
                    length=int(length) if length and length.isdigit() else None,
                    ranges=resp.headers.get("accept-ranges", "").lower() == "bytes",
                    content_range=resp.headers.get("content-range"),
                    location=resp.headers.get("location") if resp.status_code in REDIRECTS else None,
                )

            self._failures[host] += 1
            reason = repr(error) if error else f"HTTP {resp.status_code}"  # type: ignore[union-attr]
            if self._failures[host] >= self.max_failures_in_row:
                raise ServerTrouble(host, f"{self._failures[host]} failures in a row on {host}, last {reason} on {url}")
            if isinstance(error, Abandoned):
                log.warning("dropped %s", error)
                raise error
            if attempt >= self.max_retries:
                raise FetchError(f"{url}: {reason}")
            wait = _retry_after(resp)
            if wait is None:
                wait = min(300.0, 5.0 * 2**attempt)
            wait = min(wait, 900.0)
            log.warning("retry %s in %.0fs (%s)", url, wait, reason)
            self._next_at = time.monotonic() + wait
            attempt += 1
