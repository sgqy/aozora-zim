"""Text files are known by their content, not their name: the site is made by hand."""

import gzip
import io
import random
import zipfile
from dataclasses import replace

import httpx
import pytest

from aozora_zim import ziprange
from aozora_zim.aozoratext import UnreadableText, archive_kind, read_text_file
from aozora_zim.fetcher import PoliteClient
from aozora_zim.sync import Task
from test_fetcher import without_robots
from test_incremental import make_catalog, make_work, syncer

TEXT = "作品名\r\n作者名\r\n\r\n本文\r\n".encode("cp932")
LZH = bytes([22, 0]) + b"-lh5-" + bytes(40)  # a level-0 header: size, checksum, method
RAR = b"Rar!\x1a\x07\x00" + bytes(20)


def make_zip(*members: tuple[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


def test_kinds_by_first_bytes():
    assert archive_kind(make_zip(("a.txt", TEXT))) == "zip"
    assert archive_kind(gzip.compress(TEXT)) == "gzip"
    assert archive_kind(LZH) == "lzh"
    assert archive_kind(bytes([0, 0]) + b"-lh0-") == "lzh"
    assert archive_kind(RAR) == "rar"
    assert archive_kind(b"7z\xbc\xaf\x27\x1c\x00\x04") == "7z"
    assert archive_kind(b"MSCF\x00\x00\x00\x00") == "cab"
    assert archive_kind(TEXT) == "text"


def test_bare_text_and_gzip_are_read():
    assert read_text_file(TEXT) == TEXT
    assert read_text_file(gzip.compress(TEXT)) == TEXT


@pytest.mark.parametrize("data", [LZH, RAR, b"<html><body>404</body></html>\r\n", b"\x00\x01\x02binary\r\n",
                                  b"no line break"])
def test_what_cannot_be_read_is_said(data):
    with pytest.raises(UnreadableText):
        read_text_file(data)


def test_the_largest_txt_member_outside_resource_forks_is_read():
    raw = make_zip(("__MACOSX/peter/._peter.txt", b"\x00\x05\x16\x07" * 400), ("readme.txt", b"short"),
                   ("peter/peter.txt", TEXT * 10))
    member = ziprange.member_from_bytes(raw)
    assert (member.name, member.data, member.others) == ("peter/peter.txt", TEXT * 10, ("readme.txt",))
    assert read_text_file(raw) == TEXT * 10


def kana_text(lines: int, seed: int) -> bytes:
    """A text that does not compress to almost nothing."""
    rng = random.Random(seed)
    body = ("".join(rng.choice("あいうえおかきくけこさしすせそ") for _ in range(40)) for _ in range(lines))
    return ("作品名\r\n作者名\r\n\r\n" + "\r\n".join(body) + "\r\n").encode("cp932")


def test_a_zip_written_over_a_longer_one_is_read_to_its_own_end():
    # 50710 on the site: a new zip written over an older, longer one, and the file not cut short
    new_text, old_text = kana_text(50, 1), kana_text(80, 2)
    new, old = make_zip(("alice.txt", new_text)), make_zip(("alice.txt", old_text))
    raw = new + old[len(new):]
    with pytest.raises(zipfile.BadZipFile, match="CRC"):  # the old directory, still whole, is found first
        zipfile.ZipFile(io.BytesIO(raw)).read("alice.txt")
    member = ziprange.member_from_bytes(raw)
    assert (member.data, member.ends_at) == (new_text, len(new))
    assert read_text_file(raw) == new_text
    assert ziprange.member_from_bytes(new).ends_at is None


def test_a_text_member_without_txt_in_its_name():
    assert read_text_file(make_zip(("img/01.png", b"\x89PNG"), ("PETER", TEXT))) == TEXT
    with pytest.raises(UnreadableText):
        read_text_file(make_zip(("img/01.png", b"\x89PNG"), ("fig.html", b"<html>")))
    with pytest.raises(UnreadableText):
        read_text_file(make_zip(("a", TEXT), ("b", TEXT)))  # two nameless members: no guess


def test_text_files_in_other_forms_are_taken_and_fetched_whole(tmp_path):
    work = make_work(1)
    txt = replace(work.text, url=work.text.url.replace(".zip", ".txt"))
    work = replace(work, text=txt)
    assert [kind for kind, _ in work.files()] == ["textzip", "xhtml"]
    assert [kind for kind, _ in replace(work, text=replace(txt, url=txt.url + ".html")).files()] == ["xhtml"]

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("range"))
        return httpx.Response(200, content=TEXT, headers={"ETag": '"t1"'})

    s = syncer(tmp_path)
    s.client.close()
    s.client = PoliteClient("test", transport=without_robots(handler), min_interval=0)
    s.run_task(Task(txt.url, "textzip", 1, ["missing"], work_id=1, ref=txt, need_body=True), make_catalog(work))
    assert seen == [None]  # no Range: the whole file, as for an XHTML file
    assert read_text_file(s.mirror.read(txt.url)) == TEXT
    s.state.close()
    s.client.close()


def test_several_txt_members_are_reported(tmp_path):
    work = make_work(1)
    raw = make_zip(("readme.txt", b"short"), ("peter.txt", TEXT * 10))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=raw, headers={"ETag": '"z1"'})

    s = syncer(tmp_path)
    s.client.close()
    s.client = PoliteClient("test", transport=without_robots(handler), min_interval=0)
    status, body, _, _ = s.get_textzip(work.text.url, work_id=1)
    assert status == 200 and read_text_file(body) == TEXT * 10
    assert s.events["several_texts_in_zip"] == 1
    s.state.close()
    s.client.close()
