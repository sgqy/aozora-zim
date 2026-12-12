"""Pages from Aozora text zips (青空文庫形式 .txt).

A few works on Aozora come only as a text zip, and a work whose XHTML is
missing or does not convert is read from its text zip too. The text goes
through t2hs.to_xhtml, a port of the converter that made the official XHTML
files, and then through the same page conversion as those files
(convert.convert_work_html). So both kinds of source give the same markup.
"""

from __future__ import annotations

import io
import zipfile

from . import t2hs
from .catalog import cc_license
from .config import OLD_BASE
from .convert import Converted, LinkResolver, convert_work_html, decode

# Where a page made from a text zip pretends to live, when the caller gives no URL:
# links and gaiji images are resolved against it as for an official page.
_PAGE_URL = OLD_BASE + "cards/000000/files/0.html"


def read_text_zip(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".txt"))
        return zf.read(name)


def work_license(kind: str, raw: bytes) -> tuple[str, str] | None:
    """The Creative Commons license a work file states in its colophon, if any (see catalog.cc_license)."""
    try:
        data = read_text_zip(raw) if kind == "textzip" else raw
    except (zipfile.BadZipFile, StopIteration):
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
    """A text zip as a page, through the same steps as an official XHTML file."""
    text, enc, bad = decode(read_text_zip(data))
    page, warnings = text_to_xhtml(text)
    conv = convert_work_html(page, page_url or _PAGE_URL, resolve or (lambda url: None))
    conv.encoding = enc
    conv.stats["decode_errors"] = bad
    conv.stats["text_warnings"] = len(warnings)
    return conv
