"""Text zips travel by HTTP Range, and the mirror keeps only their text."""

import hashlib
import io
import random
import zipfile

import httpx
import pytest

from aozora_zim import aozoratext
from aozora_zim.fetcher import PoliteClient
from aozora_zim.sync import Syncer, SyncOptions
from test_fetcher import without_robots

URL = "https://www.aozora.gr.jp/cards/001505/files/12345_ruby_99.zip"
TEXT = ("ピーターラビットのおはなし\n\n" + "むかしむかし、あるところに……\r\n" * 200).encode("cp932")


def picture_book_zip(text: bytes = TEXT, text_first: bool = True, image_size: int = 400_000) -> bytes:
    """A zip like the picture-book ones: the text plus incompressible illustrations."""
    rng = random.Random(0)
    images = [(f"img/{i:02d}.png", rng.randbytes(image_size // 4)) for i in range(4)]
    members = [("peter.txt", text), *images] if text_first else [*images, ("peter.txt", text)]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


class RangeServer:
    """Serves one file with Range, If-Range and If-None-Match, as Apache does."""

    def __init__(self, body: bytes, ranges: bool = True) -> None:
        self.ranges = ranges
        self.log: list[str] = []
        self.set(body)

    def set(self, body: bytes) -> None:
        self.body = body
        self.etag = '"' + hashlib.md5(body).hexdigest()[:12] + '"'

    def handler(self, request: httpx.Request) -> httpx.Response:
        rng = request.headers.get("range")
        self.log.append(rng or "full")
        head = {"ETag": self.etag, "Last-Modified": "Wed, 03 Jul 2024 00:00:00 GMT"}
        if request.headers.get("if-none-match") == self.etag:
            return httpx.Response(304, headers=head)
        if_range = request.headers.get("if-range")
        if not self.ranges or not rng or (if_range and if_range != self.etag):
            return httpx.Response(200, headers=head, content=self.body)
        spec = rng.removeprefix("bytes=")
        size = len(self.body)
        if spec.startswith("-"):
            a, b = max(0, size - int(spec[1:])), size - 1
        else:
            first, last = spec.split("-")
            a, b = int(first), min(size - 1, int(last))
        head |= {"Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"}
        return httpx.Response(206, headers=head, content=self.body[a : b + 1])


def syncer(tmp_path, server: RangeServer) -> Syncer:
    s = Syncer(SyncOptions(work_dir=tmp_path, persons=False))
    s.client.close()
    s.client = PoliteClient("test", min_interval=0, transport=without_robots(server.handler))
    return s


def mirrored_members(s: Syncer) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(s.mirror.read(URL))) as zf:
        return zf.namelist()


def test_large_zip_sends_only_the_text(tmp_path):
    for text_first in (True, False):
        server = RangeServer(picture_book_zip(text_first=text_first))
        s = syncer(tmp_path / str(text_first), server)
        status, body, changed, _ = s.get_textzip(URL, work_id=12345)
        assert (status, changed) == (200, True)
        # text stored last sits inside the 64 KiB tail; stored first, it takes one more request
        assert len(server.log) == (2 if text_first else 1) and server.log[0] == "bytes=-65536"
        assert s.client.bytes < len(server.body) // 4
        assert aozoratext.read_text_file(body) == TEXT
        assert mirrored_members(s) == ["peter.txt"]
        row = s.state.resource(URL)
        assert row["sha256"] == hashlib.sha256(TEXT).hexdigest()
        assert row["size"] == len(server.body) and row["etag"] == server.etag
        s.state.close()
        s.client.close()


def test_unchanged_zip_costs_one_conditional_request(tmp_path):
    server = RangeServer(picture_book_zip())
    s = syncer(tmp_path, server)
    s.get_textzip(URL)
    server.log.clear()
    status, body, changed, _ = s.get_textzip(URL)
    assert (status, changed, len(server.log)) == (304, False, 1)
    assert aozoratext.read_text_file(body) == TEXT
    server.set(picture_book_zip(TEXT.replace("むかし".encode("cp932"), "昔".encode("cp932"))))
    status, _, changed, _ = s.get_textzip(URL)
    assert (status, changed) == (200, True)
    s.state.close()
    s.client.close()


def test_small_zip_and_servers_without_ranges_arrive_whole(tmp_path):
    small = picture_book_zip(image_size=0)
    for i, server in enumerate((RangeServer(small), RangeServer(picture_book_zip(), ranges=False))):
        s = syncer(tmp_path / str(i), server)
        status, body, changed, _ = s.get_textzip(URL)
        assert (status, changed, len(server.log)) == (200, True, 1)
        assert mirrored_members(s) == ["peter.txt"]
        s.state.close()
        s.client.close()


def test_a_zip_written_over_a_longer_one_is_read_to_its_own_end(tmp_path):
    # 58100 on the site: the old zip's end record survives and points into the new zip's directory
    rng = random.Random(3)
    longer = TEXT + "".join(rng.choice("あいうえおかきくけこさしすせそ") for _ in range(60)).encode("cp932")
    new, old = picture_book_zip(), picture_book_zip(longer)
    raw = new + old[len(new):]
    with pytest.raises(zipfile.BadZipFile, match="central directory"):
        zipfile.ZipFile(io.BytesIO(raw))
    server = RangeServer(raw)
    s = syncer(tmp_path, server)
    status, body, changed, _ = s.get_textzip(URL, work_id=12345)
    assert (status, changed) == (200, True)
    assert aozoratext.read_text_file(body) == TEXT
    assert len(server.log) == 2  # the tail, then the text member
    assert s.events["overwritten_zip"] == 1
    s.state.close()
    s.client.close()


def test_file_changing_between_requests_falls_back_to_the_new_whole_file(tmp_path):
    server = RangeServer(picture_book_zip())
    newer = picture_book_zip(TEXT + "（改訂）".encode("cp932"))
    original = server.handler

    def handler(request: httpx.Request) -> httpx.Response:
        response = original(request)
        server.set(newer)  # the file changes right after the first answer
        return response

    s = syncer(tmp_path, server)
    s.client.close()
    s.client = PoliteClient("test", min_interval=0, transport=without_robots(handler))
    status, body, _, _ = s.get_textzip(URL)
    assert status == 200 and server.log[1].startswith("bytes=")  # If-Range did not match: 200
    assert aozoratext.read_text_file(body).endswith("（改訂）".encode("cp932"))
    assert s.state.resource(URL)["etag"] == server.etag
    s.state.close()
    s.client.close()


def test_compaction_trims_zips_mirrored_whole(tmp_path):
    s = Syncer(SyncOptions(work_dir=tmp_path, persons=False))
    full = picture_book_zip()
    s.mirror.write(URL, full)
    s.state.upsert_resource(URL, kind="textzip", sha256=hashlib.sha256(full).hexdigest(), size=len(full))
    result = s.compact_textzips()
    assert result["files"] == 1 and result["bytes_saved"] > len(full) // 2
    assert mirrored_members(s) == ["peter.txt"]
    assert s.state.resource(URL)["sha256"] == hashlib.sha256(TEXT).hexdigest()
    assert s.compact_textzips()["files"] == 0
    s.state.close()
    s.client.close()
