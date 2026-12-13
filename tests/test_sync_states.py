"""What a whole sync run does in each state, against a fake 旧館 (see docs/incremental.md)."""

import csv
import hashlib
import io
import zipfile
from pathlib import Path

import httpx

from aozora_zim import sync
from aozora_zim.config import AOZORA_HOSTS, CSV_PATH, OLD_BASE, RENEWAL_BASE
from aozora_zim.fetcher import PoliteClient
from aozora_zim.state import State
from aozora_zim.sync import Syncer, SyncOptions

FIX = Path(__file__).parent / "fixtures"
CSV = "/" + CSV_PATH


def work_path(wid: int) -> str:
    return f"/cards/000081/files/{wid}_1.html"


def index_zip(work_ids, dates: dict[int, str] | None = None, base: str = OLD_BASE) -> bytes:
    """An index that lists the given works, made from the real row of 〔雨ニモマケズ〕."""
    model = next(csv.DictReader(io.StringIO((FIX / "catalog_45630.csv").read_text(encoding="utf-8"), newline="")))
    rows = []
    for wid in work_ids:
        row = dict(model)
        row.update({
            "作品ID": f"{wid:06d}", "作品名": f"作品{wid}", "図書カードURL": f"{OLD_BASE}cards/000081/card{wid}.html",
            "XHTML/HTMLファイルURL": base + work_path(wid)[1:], "テキストファイルURL": "",
            "XHTML/HTMLファイル最終更新日": (dates or {}).get(wid, "2020-01-01"), "XHTML/HTMLファイル修正回数": "0",
        })
        rows.append(row)
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(model), quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("list_person_all_extended_utf8.csv", out.getvalue().encode("utf-8-sig"))
    return buf.getvalue()


def work_page(wid: int, text: str = "本文") -> bytes:
    return f'<html><body><div class="main_text">{text}{wid}</div></body></html>'.encode()


class FakeSite:
    """The 旧館 with conditional GET, as far as a sync needs it. Answers can be overridden per path."""

    def __init__(self, work_ids) -> None:
        self.robots: str | None = None
        self.status: dict[str, int] = {}
        self.files = {"/": b"<html><body>top</body></html>", "/index_pages/whatsnew1.html": b"<html></html>",
                      CSV: index_zip(work_ids)}
        for wid in work_ids:
            self.files[work_path(wid)] = work_page(wid)
        self.log: list[tuple[str, str | None]] = []  # (path, If-None-Match)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text=self.robots) if self.robots else httpx.Response(404)
        self.log.append((path, request.headers.get("if-none-match")))
        if path in self.status:
            return httpx.Response(self.status[path])
        body = self.files.get(path)
        if body is None:
            return httpx.Response(404)
        etag = '"' + hashlib.md5(body).hexdigest()[:12] + '"'
        if request.headers.get("if-none-match") == etag:
            return httpx.Response(304, headers={"ETag": etag})
        return httpx.Response(200, content=body, headers={"ETag": etag})

    def asked(self, prefix: str = "/cards/") -> list[str]:
        return [path for path, _ in self.log if path.startswith(prefix)]


def run(tmp_path: Path, site: FakeSite, **opts) -> dict:
    site.log.clear()
    s = Syncer(SyncOptions(work_dir=tmp_path, persons=False, renewal=False, **opts))
    s.client.close()
    s.client = PoliteClient("test", min_interval=0, hosts=AOZORA_HOSTS, transport=httpx.MockTransport(site.handler))
    return s.run()


def run_both(tmp_path: Path, site: FakeSite, renewal: FakeSite, **opts) -> dict:
    """A run that also reads the 新館, served by ``renewal``."""
    site.log.clear()
    renewal.log.clear()

    def handler(request: httpx.Request) -> httpx.Response:
        return (renewal if request.url.host == "www.aozora-renewal.cloud" else site).handler(request)

    s = Syncer(SyncOptions(work_dir=tmp_path, persons=False, **opts))
    s.client.close()
    s.client = PoliteClient("test", min_interval=0, hosts=AOZORA_HOSTS, transport=httpx.MockTransport(handler))
    return s.run()


def row(tmp_path: Path, url: str):
    st = State(tmp_path / "state.sqlite")
    try:
        return st.resource(url)
    finally:
        st.close()


def mirrored(tmp_path: Path, path: str) -> bytes | None:
    file = tmp_path / "mirror" / "www.aozora.gr.jp" / path.lstrip("/")
    return file.read_bytes() if file.is_file() else None


def test_a_quiet_day_costs_three_conditional_requests(tmp_path):
    site = FakeSite([1, 2, 3])
    first = run(tmp_path, site)
    assert first["done"] == 3 and site.asked() == [work_path(1), work_path(2), work_path(3)]
    second = run(tmp_path, site)
    assert second["planned"]["tasks"] == 0
    assert [path for path, _ in site.log] == ["/", CSV, "/index_pages/whatsnew1.html"]
    assert all(etag for _, etag in site.log)  # every one conditional: 304, no body


def test_a_broken_index_is_not_stored_and_stops_the_run(tmp_path):
    site = FakeSite([1, 2])
    run(tmp_path, site)
    good = mirrored(tmp_path, CSV)
    site.files[CSV] = b"<html>maintenance</html>"
    site.files[work_path(1)] = work_page(1, "改訂")
    summary = run(tmp_path, site, revalidate=1.0)
    assert "cannot read the index of the old site" in summary["stopped"]
    assert mirrored(tmp_path, CSV) == good and site.asked() == []


def test_an_index_that_changed_too_much_waits_for_a_person(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "INDEX_GUARD", {"withdrawn": (1, 0.0), "changed": (10, 0.0), "new": (10, 0.0)})
    site = FakeSite([1, 2, 3, 4])
    run(tmp_path, site)
    good = mirrored(tmp_path, CSV)
    site.files[CSV] = index_zip([1, 2])  # works 3 and 4 gone at once
    summary = run(tmp_path, site)
    assert "2 withdrawn (limit 1)" in summary["stopped"] and summary["requests"] == 4
    assert mirrored(tmp_path, CSV) == good
    st = State(tmp_path / "state.sqlite")
    assert {r["status"] for r in st.works().values()} == {"active"}
    st.close()
    summary = run(tmp_path, site, accept_index=True)
    assert "stopped" not in summary and summary["index"]["withdrawn"] == 2
    assert mirrored(tmp_path, CSV) == site.files[CSV]


def test_a_failed_url_waits_1_2_4_days(tmp_path, monkeypatch):
    site = FakeSite([1, 2])
    site.status[work_path(2)] = 404
    run(tmp_path, site)
    url = OLD_BASE + work_path(2)[1:]
    assert (row(tmp_path, url)["failures"], row(tmp_path, url)["retry_after"]) == (1, sync.retry_date(1))
    summary = run(tmp_path, site)  # the same day: not asked again
    assert site.asked() == [] and summary["planned"]["waiting"] == 1
    monkeypatch.setattr(sync, "today", lambda: sync.retry_date(1))  # the next day
    run(tmp_path, site)
    assert site.asked() == [work_path(2)] and row(tmp_path, url)["failures"] == 2
    assert row(tmp_path, url)["retry_after"] == sync.retry_date(2)
    # a new date in the index for the work: asked at once, retry date or not
    site.files[CSV] = index_zip([1, 2], dates={2: "2021-02-02"})
    del site.status[work_path(2)]
    run(tmp_path, site)
    assert site.asked() == [work_path(2)] and row(tmp_path, url)["failures"] == 0
    assert mirrored(tmp_path, work_path(2)) == work_page(2)


def test_a_page_that_is_not_the_work_does_not_replace_it(tmp_path):
    site = FakeSite([1])
    run(tmp_path, site)
    site.files[work_path(1)] = b"<html><body>This domain is for sale.</body></html>"
    summary = run(tmp_path, site, revalidate=1.0)
    assert summary["events"].get("unexpected_body") == 1
    assert mirrored(tmp_path, work_path(1)) == work_page(1)
    assert row(tmp_path, OLD_BASE + work_path(1)[1:])["failures"] == 1


def test_a_page_from_1999_without_an_html_tag_is_a_page():
    page = ('<HEAD>\r\n  <META NAME="GENERATOR" CONTENT="Adobe PageMill 3.0J Mac">\r\n'
            '  <TITLE>作品名</TITLE>\r\n</HEAD>\r\n<BODY BGCOLOR="#FFFFFF">\r\n').encode("cp932")
    assert sync.looks_like_work(page, None) is None
    assert sync.looks_like_work(b"\x89PNG\r\n\x1a\n", None) is not None


def test_a_large_download_needs_fresh_once(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "BULK_LIMIT", 2)
    site = FakeSite([1, 2, 3])
    summary = run(tmp_path, site)
    assert "--fresh" in summary["stopped"] and site.asked() == []
    summary = run(tmp_path, site, fresh=True, max_minutes=1e-9)  # cut off before the first file
    assert summary["done"] == 0 and summary["deadline"]["tasks_left"] == 3
    summary = run(tmp_path, site)  # goes on without --fresh until the download is complete
    assert summary["done"] == 3 and "stopped" not in summary
    st = State(tmp_path / "state.sqlite")
    assert st.get_meta("bulk") is None
    st.close()


def test_robots_txt_and_refusals(tmp_path):
    site = FakeSite([1, 2, 3, 4, 5])
    site.robots = f"User-agent: *\nDisallow: {work_path(2)}\n"
    summary = run(tmp_path, site)
    assert work_path(2) not in site.asked() and summary["events"]["robots_disallowed"] == 1
    for wid in (1, 3, 4, 5):
        site.status[work_path(wid)] = 403
    summary = run(tmp_path, site, revalidate=1.0)
    assert "refused 3 requests in a row" in summary["stopped"]
    assert site.asked() == [work_path(1), work_path(3), work_path(4)]  # nothing after the 3rd refusal


def test_the_renewal_index_is_read_weekly_unless_the_old_one_changed(tmp_path):
    site = FakeSite([1])
    renewal = FakeSite([1])
    run_both(tmp_path, site, renewal)
    assert [p for p, _ in renewal.log] == ["/", CSV]
    quiet = run_both(tmp_path, site, renewal)  # nothing changed on the 旧館: the mirrored 新館 index is used
    assert renewal.log == [] and "renewal_unreadable" not in quiet["events"]
    site.files[CSV] = index_zip([1, 2])
    site.files[work_path(2)] = work_page(2)
    run_both(tmp_path, site, renewal)  # the 旧館 index changed: the 新館 one is read again
    assert [p for p, _ in renewal.log] == ["/", CSV]


def test_a_renewal_that_refuses_us_is_left_alone_for_the_run(tmp_path):
    site = FakeSite([1, 3, 5])
    renewal = FakeSite([])
    renewal.files[CSV] = index_zip([1, 2, 3, 4, 5, 6, 8], base=RENEWAL_BASE)  # 2, 4, 6, 8 only on the 新館
    for wid in (2, 4, 6, 8):
        renewal.status[work_path(wid)] = 403
    summary = run_both(tmp_path, site, renewal)
    assert "stopped" not in summary and summary["events"]["renewal_unreadable"] == 1
    assert sorted(site.asked()) == [work_path(1), work_path(3), work_path(5)]  # the 旧館 goes on
    assert len(renewal.asked()) == 3 and summary["skipped"] == 2  # nothing after the 3rd refusal
    assert summary["done"] == 5
