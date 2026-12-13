"""Pages from Aozora text zips (青空文庫形式 .txt).

A few works on Aozora come only as a text zip, and a work whose XHTML is
missing or does not convert is read from its text zip too. The text goes
through t2hs.to_xhtml, a port of the converter that made the official XHTML
files, and then through the same page conversion as those files
(convert.convert_work_html). So both kinds of source give the same markup.
"""

from __future__ import annotations

import gzip
import re
import zipfile
import zlib

from . import t2hs, ziprange
from .catalog import cc_license
from .config import OLD_BASE
from .convert import Converted, LinkResolver, convert_work_html, decode

# Where a page made from a text zip pretends to live, when the caller gives no URL:
# links and gaiji images are resolved against it as for an official page.
_PAGE_URL = OLD_BASE + "cards/000000/files/0.html"


class UnreadableText(ValueError):
    """A text file in a form this program does not read; the build reads the XHTML instead."""


_LZH_METHOD = re.compile(rb"-(?:lh[0-9a-z]|lz[s45]|pm[0-2])-")


def archive_kind(data: bytes) -> str:
    """What a text file is, by its first bytes: zip, lzh, gzip, rar, 7z, cab, sit or text."""
    if data[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"
    if _LZH_METHOD.fullmatch(data[2:7]):  # the method of the first header, at the same place in all levels
        return "lzh"
    if data[:2] == b"\x1f\x8b":
        return "gzip"
    if data[:6] == b"Rar!\x1a\x07":
        return "rar"
    if data[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if data[:4] == b"MSCF":
        return "cab"
    if data[:4] == b"SIT!" or data[:8] == b"StuffIt ":
        return "sit"
    return "text"


def read_text_file(data: bytes) -> bytes:
    """The text in a text file from Aozora.

    The site publishes its texts as zips, but it is made by hand, so the file is
    known by its content rather than its name. A zip, a gzip file or bare text is
    read. An LZH, RAR, 7z, CAB or StuffIt archive raises UnreadableText, as does
    anything that does not look like text: in January 2026 the site held no file
    of these kinds (docs/selection.md), so there is no decoder for them.
    """
    kind = archive_kind(data)
    if kind == "zip":
        try:
            return ziprange.member_from_bytes(data).data
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as exc:
            raise UnreadableText(f"zip: {exc}") from exc
    if kind == "gzip":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError, zlib.error) as exc:
            raise UnreadableText(f"gzip: {exc}") from exc
    elif kind != "text":
        raise UnreadableText(f"{kind} archive, which this program does not read")
    head = data[:4096]  # a text has its header lines at the top; a page or binary data is not a text
    if b"\x00" in head or head.lstrip().startswith(b"<") or not (b"\n" in head or b"\r" in head):
        raise UnreadableText("not a text file")
    return data


def work_license(kind: str, raw: bytes) -> tuple[str, str] | None:
    """The Creative Commons license a work file states in its colophon, if any (see catalog.cc_license)."""
    try:
        data = read_text_file(raw) if kind == "textzip" else raw
    except UnreadableText:
        return None
    text, _, _ = decode(data)
    return cc_license(text)


def text_to_xhtml(text: str) -> tuple[bytes, list[str]]:
    """The official page for a decoded text, as UTF-8 bytes, and what t2hs reported about the text."""
    result = t2hs.to_xhtml(text)
    page = result.xhtml.replace('encoding="Shift_JIS"', 'encoding="UTF-8"', 1)
    page = page.replace("charset=Shift_JIS", "charset=UTF-8", 1)
    return page.encode("utf-8"), result.warnings


def convert_text_zip(data: bytes, page_url: str = "", resolve: LinkResolver | None = None) -> Converted:
    """A text file (see read_text_file) as a page, through the same steps as an official XHTML file."""
    text, enc, bad = decode(read_text_file(data))
    page, warnings = text_to_xhtml(text)
    conv = convert_work_html(page, page_url or _PAGE_URL, resolve or (lambda url: None))
    conv.encoding = enc
    conv.stats["decode_errors"] = bad
    conv.stats["text_warnings"] = len(warnings)
    return conv
