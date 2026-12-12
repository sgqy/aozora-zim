"""Map Aozora gaiji references to Unicode.

Aozora XHTML files are Shift_JIS (JIS X 0208), so every JIS X 0213 character
outside it is drawn as an image named after its plane-row-cell code, for example
``gaiji/2-86/2-86-78.png``. Once the page is UTF-8, the character itself can be
used. Some codes map to two code points (kana with a semi-voiced mark, accented
Latin), which EUC-JIS-2004 decoding handles.

Older files often describe a gaiji without a code: ※［＃「てへん＋劣」、176-8］.
Such a description is looked up, exactly, in a table made from Aozora Bunko's
official gaiji dictionary (外字注記辞書); scripts/make_gaiji_table.py makes it.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources

IMG_CODE = re.compile(r"gaiji/(\d)-(\d{1,2})/\1-\2-(\d{1,2})\.png$")
# Older HTML files: ../../../gaiji0213/149/2_88_74.gif (plane_row_cell)
IMG_CODE_LEGACY = re.compile(r"gaiji0213/\d+/([12])_(\d{1,2})_(\d{1,2})\.(?:gif|png)$", re.I)
# Text notation, e.g. ※［＃「言＋墟のつくり」、第4水準2-88-74］ or ［＃「口＋世」、U+546D、ページ数-行数］
NOTE_JIS = re.compile(r"(?:第[34]水準|、)([12])-(\d{1,2})-(\d{1,2})(?=[、］)]|$)")
NOTE_UCS = re.compile(r"U\+([0-9A-Fa-f]{4,6})")
# What follows the description at the end of a note: the code, and the page
# and line in the source book (176-8, 164-下-18) or the dictionary's
# placeholder for them.
NOTE_TAIL = re.compile(
    r"、(?:\d+(?:-[上中下])?-\d+|ページ数-行数|U\+[0-9A-Fa-f]{4,6}|(?:第[34]水準)?[12]-\d{1,2}-\d{1,2})$"
)
_WRAPS = (("［＃", "］"), ("(", ")"), ("（", "）"))

# The codes outside JIS X 0208 where Python's EUC-JIS-2004 decoder and the
# Project X0213 table (https://x0213.org/codetable/jisx0213-2004-std.txt) part
# ways. The table wins: the official gaiji dictionary follows it. Inside
# JIS X 0208 the decoder agrees with cp932, which decodes the text itself.
_X0213 = {(1, 2, 54): "｟", (1, 2, 55): "｠"}  # ｟ ｠, not ⦅ ⦆


@lru_cache(maxsize=None)
def jisx0213(plane: int, row: int, cell: int) -> str | None:
    """Unicode text for a JIS X 0213 plane-row-cell code, or None if unassigned."""
    if plane not in (1, 2) or not (1 <= row <= 94 and 1 <= cell <= 94):
        return None
    if (plane, row, cell) in _X0213:
        return _X0213[(plane, row, cell)]
    raw = bytes([0xA0 + row, 0xA0 + cell])
    if plane == 2:
        raw = b"\x8f" + raw
    try:
        text = raw.decode("euc_jis_2004")
    except UnicodeDecodeError:
        return None
    return text or None


def from_img_src(src: str) -> str | None:
    m = IMG_CODE.search(src) or IMG_CODE_LEGACY.search(src)
    if not m:
        return None
    return jisx0213(int(m[1]), int(m[2]), int(m[3]))


def from_note(note: str) -> str | None:
    """Unicode for the code inside a ［＃…］ gaiji note, if it names one."""
    m = NOTE_UCS.search(note)
    if m:
        cp = int(m[1], 16)
        if cp <= 0x10FFFF:
            return chr(cp)
    m = NOTE_JIS.search(note)
    if m:
        return jisx0213(int(m[1]), int(m[2]), int(m[3]))
    return None


def description(note: str) -> str:
    """The description in a gaiji note, without the code and the place.

    ※［＃「てへん＋劣」、第3水準1-84-77］, ※(「てへん＋劣」、176-8) and
    「てへん＋劣」、176-8 all give 「てへん＋劣」.
    """
    s = note.strip()
    if s.startswith("※"):
        s = s[1:]
    for start, end in _WRAPS:
        if s.startswith(start) and s.endswith(end):
            s = s[len(start):-len(end)]
            break
    while m := NOTE_TAIL.search(s):
        s = s[: m.start()]
    return s.strip()


@lru_cache(maxsize=1)
def _dictionary() -> dict[str, str]:
    path = resources.files("aozora_zim").joinpath("data", "gaiji_descriptions.json")
    return json.loads(path.read_text(encoding="utf-8"))["entries"]


def from_dictionary(note: str) -> str | None:
    """The character the official gaiji dictionary gives for the description
    in a note that names no code. The description must match exactly."""
    if NOTE_UCS.search(note) or NOTE_JIS.search(note):
        return None
    return _dictionary().get(description(note))
