"""Politeness rules of the HTTP client, checked against a mock server."""

import contextlib
import http.server
import threading
import time

import httpx
import pytest

from aozora_zim import fetcher
from aozora_zim.fetcher import Abandoned, Disallowed, FetchError, PoliteClient, Refused, RobotsUnavailable, ServerTrouble


def without_robots(handler) -> httpx.MockTransport:
    """A mock server whose robots.txt is missing (404): every URL is allowed."""

    def serve(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404) if request.url.path == "/robots.txt" else handler(request)

    return httpx.MockTransport(serve)


def client(handler, robots: str | None = None, **kw) -> PoliteClient:
    """A client against a mock server. robots.txt is missing unless ``robots`` gives its text."""
    if robots is None:
        return PoliteClient("test-agent", transport=without_robots(handler), **kw)

    def serve(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=robots) if request.url.path == "/robots.txt" else handler(request)

    return PoliteClient("test-agent", transport=httpx.MockTransport(serve), **kw)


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


def _trickle(parts: list[bytes], pause: float):
    """A body that comes one part at a time, ``pause`` seconds apart."""
    for part in parts:
        time.sleep(pause)
        yield part


def test_a_body_that_comes_too_slowly_is_dropped_and_the_crawl_goes_on():
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/slow":
            return httpx.Response(200, content=_trickle([b"x"] * 100, 0.05))
        return httpx.Response(200, content=b"ok")

    c = client(handler, min_interval=0, low_speed=1000, low_speed_time=0.3)
    started = time.monotonic()
    with pytest.raises(Abandoned):
        c.fetch("https://example.test/slow")
    assert time.monotonic() - started < 1.5  # dropped after about 0.3 s, not after the 5 s of trickle
    assert paths.count("/slow") == 1  # and not asked for again in this run
    assert c.fetch("https://example.test/next").content == b"ok"


def test_a_slow_start_is_not_held_against_a_body():
    def body():
        yield b"x"
        time.sleep(0.25)  # nothing for most of the first window
        yield from _trickle([b"y" * 1000] * 50, 0.01)  # then 100 kB/s for 0.5 s

    c = client(lambda request: httpx.Response(200, content=body()), min_interval=0, low_speed=1000, low_speed_time=0.3)
    assert len(c.fetch("https://example.test/a").content) == 50_001


def test_a_body_that_never_ends_is_dropped():
    c = client(lambda request: httpx.Response(200, content=_trickle([b"x" * 1000] * 100, 0.01)),
               min_interval=0, low_speed=10, low_speed_time=10, max_time=0.2)
    started = time.monotonic()
    with pytest.raises(Abandoned):
        c.fetch("https://example.test/a")
    assert time.monotonic() - started < 0.8


def test_a_body_that_grows_too_large_is_dropped():
    c = client(lambda request: httpx.Response(200, content=b"x" * 5000), min_interval=0, max_body=4096)
    with pytest.raises(Abandoned):
        c.fetch("https://example.test/a")


def test_dropped_bodies_in_a_row_stop_asking_the_host():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_trickle([b"x"] * 100, 0.05))

    c = client(handler, min_interval=0, low_speed=1000, low_speed_time=0.15, max_failures_in_row=2)
    with pytest.raises(Abandoned):
        c.fetch("https://example.test/a")
    with pytest.raises(ServerTrouble):
        c.fetch("https://example.test/b")


class _Abnormal(http.server.BaseHTTPRequestHandler):
    """A local server whose /trickle sends a byte every 50 ms and whose /silent sends nothing.

    Their bodies have no Content-Length and end when the connection closes:
    some security software on Windows holds back a body of known length on
    the loopback until all of it has come.
    """

    disable_nagle_algorithm = True  # each byte goes out at once

    def do_GET(self):
        try:
            if self.path == "/robots.txt":
                self.send_error(404)
                return
            if self.path == "/ok":
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            for _ in range(200):
                time.sleep(0.05)
                if self.path == "/trickle":
                    self.wfile.write(b"x")
                    self.wfile.flush()
        except OSError:
            pass  # the client hung up

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def _abnormal_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Abnormal)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_abnormal_connections_end_and_the_next_request_goes_on(monkeypatch):
    monkeypatch.setattr(fetcher, "LATENCY_FACTOR", 0)  # no idle time after the slow requests
    with _abnormal_server() as site:
        c = PoliteClient("test-agent", min_interval=0, timeout=1.0, max_retries=0, low_speed=1000, low_speed_time=0.3)
        started = time.monotonic()
        with pytest.raises(Abandoned):
            c.fetch(site + "/trickle")  # a byte every 50 ms: no read times out, but far too slow
        assert time.monotonic() - started < 1.0
        with pytest.raises(FetchError):
            c.fetch(site + "/silent")  # nothing after the headers: the read times out
        assert time.monotonic() - started < 3  # not the 10 s the server would take
        assert c.fetch(site + "/ok").content == b"ok"


def test_user_agent_names_who_runs_the_crawl(monkeypatch):
    """--contact, then AOZORA_ZIM_CONTACT, then the repository in GitHub Actions, then the ignored _local.py."""
    import sys
    import types

    from aozora_zim.config import user_agent

    for name in ("AOZORA_ZIM_CONTACT", "GITHUB_ACTIONS", "GITHUB_SERVER_URL", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(sys.modules, "aozora_zim._local", None)  # no local file
    assert "contact" not in user_agent()
    monkeypatch.setitem(sys.modules, "aozora_zim._local", types.SimpleNamespace(CONTACT="https://example.org/local"))
    assert user_agent().endswith(" contact: https://example.org/local")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/aozora-zim")
    assert user_agent().endswith(" contact: https://github.com/someone/aozora-zim")
    monkeypatch.setenv("AOZORA_ZIM_CONTACT", "https://example.org/env")
    assert user_agent().endswith(" contact: https://example.org/env")
    assert user_agent("https://example.org/arg").endswith(" contact: https://example.org/arg")
    assert user_agent().startswith("aozora-zim/") and user_agent().count("contact:") == 1


def test_robots_txt_is_read_once_per_host_and_obeyed():
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.url.host}{request.url.path}")
        if request.url.path == "/robots.txt":
            if request.url.host == "a.test":
                return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
            return httpx.Response(404)  # no robots.txt: everything is allowed
        return httpx.Response(200, content=b"<html>")

    c = PoliteClient("test-agent", min_interval=0, transport=httpx.MockTransport(handler))
    c.fetch("https://a.test/open.html")
    with pytest.raises(Disallowed):
        c.fetch("https://a.test/private/x.html")
    c.fetch("https://b.test/private/x.html")
    c.fetch("https://a.test/open2.html")
    assert asked == ["a.test/robots.txt", "a.test/open.html", "b.test/robots.txt", "b.test/private/x.html",
                     "a.test/open2.html"]


def test_unreachable_robots_txt_closes_the_host(monkeypatch):
    monkeypatch.setattr(fetcher, "_retry_after", lambda resp: 0.0)
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(503)

    c = PoliteClient("test-agent", min_interval=0, max_retries=1, transport=httpx.MockTransport(handler))
    with pytest.raises(RobotsUnavailable):
        c.fetch("https://a.test/page.html")
    assert asked == ["/robots.txt", "/robots.txt"]  # the page itself is never asked for


def test_crawl_delay_and_request_rate_slow_us_down():
    for rules, expected in (
        ("User-agent: *\nCrawl-delay: 3\n", 3.0),
        ("User-agent: test-agent\nRequest-rate: 1/5\n", 5.0),
        ("User-agent: somebot\nCrawl-delay: 30\n", 0.5),  # for another crawler
    ):
        c = client(lambda request: httpx.Response(200), robots=rules, min_interval=0.5)
        c.rules("https://example.test/")
        assert c.min_interval == expected


def test_redirects_are_paced_and_stay_on_the_site():
    starts = []

    def handler(request: httpx.Request) -> httpx.Response:
        starts.append((time.monotonic(), str(request.url)))
        if request.url.path == "/old.html":
            return httpx.Response(301, headers={"Location": "/new.html"})
        if request.url.path == "/away.html":
            return httpx.Response(302, headers={"Location": "https://elsewhere.test/page.html"})
        return httpx.Response(200, content=b"<html>")

    c = client(handler, min_interval=0.2, hosts=["example.test"])
    res = c.fetch("https://example.test/old.html")
    assert (res.status, res.url, res.redirects) == (200, "https://example.test/new.html", 1)
    assert starts[1][0] - starts[0][0] >= 0.2  # the second hop waited its turn
    res = c.fetch("https://example.test/away.html")
    assert (res.status, res.location) == (302, "https://elsewhere.test/page.html")
    assert not any("elsewhere" in url for _, url in starts)


def test_refusals_in_a_row_stop_asking_the_host():
    answers = iter([403, 200, 403, 403, 404, 403])
    c = client(lambda request: httpx.Response(next(answers)), min_interval=0)
    assert [c.fetch(f"https://example.test/{i}").status for i in range(5)] == [403, 200, 403, 403, 404]
    with pytest.raises(Refused):
        c.fetch("https://example.test/5")  # the 3rd refusal since the last success


def test_trouble_on_one_host_does_not_stop_another(monkeypatch):
    monkeypatch.setattr(fetcher, "_retry_after", lambda resp: 0.0)
    c = client(lambda request: httpx.Response(500 if request.url.host == "down.test" else 200),
               min_interval=0, max_retries=1, max_failures_in_row=3)
    with pytest.raises(FetchError):
        c.fetch("https://down.test/a")
    assert c.fetch("https://up.test/a").status == 200
    with pytest.raises(ServerTrouble) as info:
        c.fetch("https://down.test/b")
    assert info.value.host == "down.test"
