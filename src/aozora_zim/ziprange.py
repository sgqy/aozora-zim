"""Read the text member of a remote zip with HTTP Range requests.

Some Aozora text zips carry a picture book's illustrations next to a few
kilobytes of text: 8–20 MB to download for a page of words. ``read_member``
finds the zip's central directory in a tail the caller already fetched, then
asks only for the bytes of the text member. The mirror keeps a small zip that
holds that member alone (``text_only_zip``).
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from typing import Any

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


def text_info(zf: zipfile.ZipFile) -> zipfile.ZipInfo:
    """The member the build reads: the first one whose name ends in .txt."""
    for info in zf.infolist():
        if info.filename.lower().endswith(".txt") and not info.is_dir():
            return info
    raise zipfile.BadZipFile("the zip holds no .txt member")


def read_member(fetch_range: FetchRange, size: int, tail_start: int, tail: bytes) -> tuple[str, bytes, int]:
    """(name, bytes, further requests) of the text member of a remote zip of ``size`` bytes.

    ``tail`` is the end of the file, starting at ``tail_start``. Only the text
    member's own bytes are fetched, in one request; zipfile checks its CRC-32.
    """
    reader = RangeReader(fetch_range, size)
    reader.add(tail_start, tail)
    with zipfile.ZipFile(reader) as zf:
        info = text_info(zf)
        name_len = len(info.orig_filename.encode("utf-8"))
        reader.prefetch(info.header_offset, info.header_offset + 30 + name_len + SLACK + info.compress_size)
        data = zf.read(info)
    return info.filename, data, reader.requests


def member_from_bytes(raw: bytes) -> tuple[str, bytes]:
    """(name, bytes) of the text member of a zip that is already in memory."""
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        info = text_info(zf)
        return info.filename, zf.read(info)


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
