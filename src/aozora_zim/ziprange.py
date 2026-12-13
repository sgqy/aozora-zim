"""Read the text member of a remote zip with HTTP Range requests.

Some Aozora text zips carry a picture book's illustrations next to a few
kilobytes of text: 8–20 MB to download for a page of words. ``read_member``
finds the zip's central directory in a tail the caller already fetched, then
asks only for the bytes of the text member. The mirror keeps a small zip that
holds that member alone (``text_only_zip``).

Two text zips on the site were written over an older, longer zip, and the file
was not cut short: the old zip's last bytes, its central directory and end
record, follow the new end record. Readers find the old end first, and its
directory points at the old members. When the zip that ends where the file
ends cannot be read, ``read_member`` and ``member_from_bytes`` read the zip
that ends at each earlier end record, the last one first.
"""

from __future__ import annotations

import io
import re
import zipfile
import zlib
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any, NamedTuple

TAIL = 64 * 1024  # the first request asks for this many bytes from the end of the file
MIN_FETCH = 16 * 1024  # smallest range asked for when zipfile reads past what is at hand
SLACK = 2048  # room for the local header's file name and extra field

FetchRange = Callable[[int, int], bytes]  # (first byte, last byte), both inclusive -> bytes


class Changed(Exception):
    """The server answered a range request with the whole file: it changed since the first request."""

    def __init__(self, response: Any) -> None:
        super().__init__("the file changed between range requests")
        self.response = response


class RangeReader(io.RawIOBase):
    """A seekable, read-only view of a remote file, built from the byte spans fetched so far."""

    def __init__(self, fetch_range: FetchRange, size: int) -> None:
        super().__init__()
        self._fetch = fetch_range
        self._size = size
        self._pos = 0
        self._spans: list[tuple[int, bytes]] = []
        self.requests = 0

    def add(self, start: int, data: bytes) -> None:
        self._spans.append((start, data))

    def cut(self, size: int) -> None:
        """Look as if the file ended after ``size`` bytes. The spans fetched so far stay at hand."""
        self._size = size
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._size}[whence]
        self._pos = max(0, base + offset)
        return self._pos

    def _slice(self, a: int, b: int) -> bytes | None:
        for start, data in self._spans:
            if start <= a and b <= start + len(data):
                return data[a - start : b - start]
        return None

    def prefetch(self, a: int, b: int) -> None:
        """Make sure bytes [a, b) are at hand, with one request if they are not."""
        a, b = max(0, a), min(self._size, b)
        if a >= b or self._slice(a, b) is not None:
            return
        data = self._fetch(a, b - 1)
        self.requests += 1
        if len(data) != b - a:
            raise OSError(f"asked for {b - a} bytes at offset {a}, got {len(data)}")
        self._spans.append((a, data))

    def read(self, size: int | None = -1) -> bytes:
        a = self._pos
        b = self._size if size is None or size < 0 else min(self._size, a + size)
        if a >= b:
            return b""
        data = self._slice(a, b)
        if data is None:
            self.prefetch(a, max(b, a + MIN_FETCH))
            data = self._slice(a, b)
            assert data is not None
        self._pos = b
        return data

    def readinto(self, buffer: Any) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)


class TextMember(NamedTuple):
    """The text member of a zip, the requests it took, and other .txt members passed over.

    ``ends_at`` is set when the zip read ends before the file does, with the
    bytes of an older zip after it.
    """

    name: str
    data: bytes
    requests: int = 0
    others: tuple[str, ...] = ()
    ends_at: int | None = None


# Members that are plainly not the text.
_NOT_TEXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".html", ".htm", ".css", ".js", ".pdf", ".ebk", ".book",
             ".ttz", ".zip", ".lzh")


def text_candidates(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The members that may be the text, largest first.

    These are the .txt files, leaving out folders and the ._ files that macOS
    adds for resource forks. A zip without a .txt file may still hold the text
    under another name: a single member that is plainly nothing else counts.
    """
    files = [i for i in zf.infolist()
             if not i.is_dir() and "__MACOSX/" not in i.filename and not PurePosixPath(i.filename).name.startswith("._")]
    texts = [i for i in files if i.filename.lower().rstrip().endswith(".txt")]
    if not texts:
        rest = [i for i in files if not i.filename.lower().endswith(_NOT_TEXT)]
        texts = rest if len(rest) == 1 else []
    return sorted(texts, key=lambda i: -i.file_size)  # equal sizes keep the order of the zip


def _pick(zf: zipfile.ZipFile) -> tuple[zipfile.ZipInfo, tuple[str, ...]]:
    found = text_candidates(zf)
    if not found:
        raise zipfile.BadZipFile("the zip holds no .txt member")
    return found[0], tuple(i.filename for i in found[1:])


def text_info(zf: zipfile.ZipFile) -> zipfile.ZipInfo:
    """The member the build reads: the largest .txt file (see text_candidates)."""
    return _pick(zf)[0]


_END_RECORD = re.compile(rb"PK\x05\x06")
_BROKEN = (zipfile.BadZipFile, zlib.error, EOFError)  # what a zip with a wrong directory raises


def _earlier_ends(data: bytes, start: int, size: int) -> list[int]:
    """Where a zip would end if the file were cut after an end record before its last, the last first.

    ``data`` holds the bytes of the file from ``start`` on.
    """
    ends = []
    for m in _END_RECORD.finditer(data):
        at = m.start()
        if at + 22 <= len(data):
            end = start + at + 22 + int.from_bytes(data[at + 20 : at + 22], "little")  # with its comment
            if end < size and end not in ends:
                ends.append(end)
    return ends[::-1]


def read_member(fetch_range: FetchRange, size: int, tail_start: int, tail: bytes) -> TextMember:
    """The text member of a remote zip of ``size`` bytes.

    ``tail`` is the end of the file, starting at ``tail_start``. Only the text
    member's own bytes are fetched, in one request; zipfile checks its CRC-32.
    An earlier zip is looked for in the tail only.
    """
    reader = RangeReader(fetch_range, size)
    reader.add(tail_start, tail)
    failure: Exception | None = None
    for end in [size, *_earlier_ends(tail, tail_start, size)]:
        reader.cut(end)
        try:
            with zipfile.ZipFile(reader) as zf:
                info, others = _pick(zf)
                name_len = len(info.orig_filename.encode("utf-8"))
                reader.prefetch(info.header_offset, info.header_offset + 30 + name_len + SLACK + info.compress_size)
                data = zf.read(info)
        except _BROKEN as exc:
            failure = failure or exc
            continue
        return TextMember(info.filename, data, reader.requests, others, None if end == size else end)
    assert failure is not None
    raise failure


def member_from_bytes(raw: bytes) -> TextMember:
    """The text member of a zip that is already in memory."""
    failure: Exception | None = None
    for end in [len(raw), *_earlier_ends(raw, 0, len(raw))]:
        try:
            with zipfile.ZipFile(io.BytesIO(raw[:end])) as zf:
                info, others = _pick(zf)
                data = zf.read(info)
        except _BROKEN as exc:
            failure = failure or exc
            continue
        return TextMember(info.filename, data, 0, others, None if end == len(raw) else end)
    assert failure is not None
    raise failure


def text_only_zip(name: str, data: bytes) -> bytes:
    """A small zip with just the text member, kept in the mirror in place of the original."""
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(info, data)
    return buf.getvalue()
