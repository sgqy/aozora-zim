"""Politeness rules of the HTTP client, checked against a mock server."""

import time

import httpx
import pytest

from aozora_zim import fetcher
from aozora_zim.fetcher import FetchError, PoliteClient, ServerTrouble


def client(handler, **kw) -> PoliteClient:
    return PoliteClient("test-agent", transport=httpx.MockTransport(handler), **kw)


def test_requests_are_spaced_and_conditional():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((time.monotonic(), dict(request.headers)))
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=b"body", headers={"ETag": '"v1"', "Last-Modified": "Wed, 03 Jul 2024 18:34:01 GMT"})

    c = client(handler, min_interval=0.3)
    first = c.fetch("https://example.test/a")
    second = c.fetch("https://example.test/a", etag=first.etag, last_modified=first.last_modified)
    assert (first.status, second.status) == (200, 304)
    assert seen[1][0] - seen[0][0] >= 0.3
    assert seen[1][1]["if-none-match"] == '"v1"'
    assert seen[1][1]["if-modified-since"] == "Wed, 03 Jul 2024 18:34:01 GMT"
    assert seen[0][1]["user-agent"] == "test-agent"


def test_slow_responses_slow_us_down(monkeypatch):
    starts = []

    def handler(request: httpx.Request) -> httpx.Response:
        starts.append(time.monotonic())
        time.sleep(0.25)
        return httpx.Response(200, content=b"x")

    c = client(handler, min_interval=0.05)
    c.fetch("https://example.test/a")
    c.fetch("https://example.test/b")
    # 0.25 s spent serving, so at least 0.25 s more of idle time before the next start
    assert starts[1] - starts[0] >= 0.5


def test_retry_after_is_honoured(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(time.monotonic())
        if len(calls) == 1:
            return httpx.Response(503, headers={"Retry-After": "1"})
        return httpx.Response(200, content=b"ok")

    c = client(handler, min_interval=0.01)
    assert c.fetch("https://example.test/a").status == 200
    assert calls[1] - calls[0] >= 1.0


def test_gives_up_and_stops_the_run(monkeypatch):
    monkeypatch.setattr(fetcher, "_retry_after", lambda resp: 0.0)
    c = client(lambda request: httpx.Response(500), min_interval=0.0, max_retries=1, max_failures_in_row=3)
    with pytest.raises(FetchError):
        c.fetch("https://example.test/a")  # 2 failures: one URL gives up
    with pytest.raises(ServerTrouble):
        c.fetch("https://example.test/b")  # the 3rd failure in a row stops everything
