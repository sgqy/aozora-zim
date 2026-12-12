"""Long texts in chunks that the browser lays out only near the window.

A reading page holds a whole work. On a slow phone the longest ones, 1-3 MB of
HTML, take 5-20 s to lay out, vertical text the longest (docs/reading.md). So
the middle of a long text is wrapped in chunks of about CHUNK characters, which
style.css marks content-visibility: auto. A chunk out of sight is not laid out:
it takes the block size estimated here, and its real size once it has come near
the window. The work stays one page, so its address, the search, find in page,
text to speech and printing work as before.

The chunks must not change the lines. A chunk starts and ends at a line break
(<br>) that is a child of the text itself, never inside a block. The browser
clips each chunk at its edges (content-visibility implies paint containment):
style.css gives a chunk room above its first line for ruby, and a chunk ends
only where its last line has no emphasis marks below it. Chromium still sets
the first line of a block 2 px lower when ruby rises above it, so a chunk
starts where the next line has no ruby or marks above it, if there is such a
place within another CHUNK characters. The text before the first chunk and
after the last one stays as it is: the margins of its first and last blocks
still collapse with those around the text. Without the chunk tags the HTML is
the same as before; a text that would not come back the same is left whole.
"""

import math
import re

from lxml import etree
from lxml import html as lhtml

CHUNK = 20_000  # characters of HTML in a chunk
LONG = 50_000  # a shorter text stays whole; 50,000 characters are about 100 KB
FIRST_LINE = 120  # characters that may share the first line of a chunk: 75 fit a column on a tall screen
FLOAT_LINES = 3  # lines after a 窓見出し, which floats beside them, that stay in its chunk
LINE_CHARS = 32  # characters in a line, for the estimate: a phone fits about 21, a wide window 44
LINE_HEIGHT = 1.95  # em, as style.css sets for the text

_BLOCKS = {"div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "blockquote", "pre", "hr"}
_COLLAPSED = re.compile(r"[ \t\r\n\f]+")  # not U+3000, the ideographic space, which takes room
# Classes of style.css that draw outside the line: emphasis marks above (or right of) the text,
# and a box around it. The same marks below (or left of) it end in _after. 窓見出し float.
_MARKS_ABOVE = {
    "sesame_dot", "white_sesame_dot", "black_circle", "white_circle", "black_up-pointing_triangle",
    "white_up-pointing_triangle", "bullseye", "fisheye", "saltire", "keigakomi",
}
_FLOATS = {"mado-o-midashi", "mado-naka-midashi", "mado-ko-midashi"}


def chunk_text(body: str) -> str:
    """The text of a work (a div.main_text) in chunks, or as it is when it is short."""
    if len(body) < LONG:
        return body
    try:
        main = lhtml.fragment_fromstring(body)
    except (etree.ParserError, ValueError):
        return body
    if _html(main) != body:  # the parser would change something: keep the text as it is
        return body
    children = list(main)
    cuts = _cuts(main, children)
    if len(cuts) < 2:
        return body
    chunks, before = [], children[cuts[0]]
    for a, b in zip(cuts, cuts[1:]):
        chunk = etree.Element("div")
        chunk.set("class", "az-chunk")
        chunk.text, children[a].tail = children[a].tail, None
        before.addnext(chunk)
        chunk.extend(children[a + 1 : b + 1])
        chunks.append(chunk)
        before = chunk
    before.tail, children[cuts[-1]].tail = children[cuts[-1]].tail, None
    for chunk in chunks:
        chunk.set("style", f"--az-size:{estimate(chunk.text, list(chunk)):.1f}em")
    return _html(main)


def _html(el: etree._Element) -> str:
    return etree.tostring(el, encoding="unicode", method="html", with_tail=False)


def _tag(el: etree._Element) -> str:
    return el.tag if isinstance(el.tag, str) else ""


def _classes(el: etree._Element) -> set[str]:
    return set((el.get("class") or "").split()) if _tag(el) else set()


def _cuts(main: etree._Element, children: list[etree._Element]) -> list[int]:
    """The children, all <br>, after which a chunk ends, CHUNK to 2 * CHUNK characters apart."""
    cuts, size, since_float = [], len(main.text or ""), FLOAT_LINES
    for i, child in enumerate(children):
        html = etree.tostring(child, encoding="unicode", method="html", with_tail=True)
        size += len(html)
        if "mado-" in html and any(_classes(el) & _FLOATS for el in child.iter()):
            since_float = 0
        if child.tag != "br":
            continue
        since_float += 1
        if size < CHUNK or since_float <= FLOAT_LINES or not _ends_clean(children, i):
            continue
        if size >= 2 * CHUNK or _opens_clean(children, i):
            cuts.append(i)
            size = 0
    return cuts


def _ends_clean(children: list[etree._Element], i: int) -> bool:
    """Whether the line that the <br> children[i] ends has no marks below it."""
    for j in range(i - 1, -1, -1):
        el = children[j]
        if _tag(el) == "br" or _tag(el) in _BLOCKS:
            return True
        if any(c.endswith("_after") or c == "keigakomi" for e in el.iter() for c in _classes(e)):
            return False
    return True


class _LineEnds(Exception):
    pass


def _opens_clean(children: list[etree._Element], i: int) -> bool:
    """Whether the line after the <br> children[i] has no ruby or marks above it in its first
    FIRST_LINE characters."""
    seen = 0

    def text(t: str | None) -> None:
        nonlocal seen
        seen += _visible(t)
        if seen >= FIRST_LINE:
            raise _LineEnds

    def clean(el: etree._Element) -> bool:
        tag = _tag(el)
        if tag == "br" or (tag in _BLOCKS and seen):
            raise _LineEnds
        if tag == "ruby" or _classes(el) & _MARKS_ABOVE:
            return False
        text(el.text)
        for child in el:
            if not clean(child):
                return False
            text(child.tail)
        if tag in _BLOCKS and seen:
            raise _LineEnds
        return True

    try:
        text(children[i].tail)
        for j in range(i + 1, len(children)):
            if not clean(children[j]):
                return False
            text(children[j].tail)
    except _LineEnds:
        pass
    return True


def estimate(lead: str | None, run: list[etree._Element]) -> float:
    """The block size of a chunk in em, before the browser has laid it out: its lines times the
    line height. A line is the text up to a <br> or a block, wrapped at LINE_CHARS characters;
    ruby readings take no line of their own."""
    lines = 0
    chars = _visible(lead)

    def end_line(always: bool) -> None:
        nonlocal lines, chars
        if always or chars:
            lines += max(1, math.ceil(chars / LINE_CHARS))
        chars = 0

    def visit(el: etree._Element) -> None:
        nonlocal chars
        tag = _tag(el)
        if tag == "br":
            end_line(True)
        elif tag not in ("rt", "rp"):
            if tag in _BLOCKS:
                end_line(False)
            chars += _visible(el.text)
            for child in el:
                visit(child)
            if tag in _BLOCKS:
                end_line(False)
        chars += _visible(el.tail)

    for el in run:
        visit(el)
    end_line(False)
    return max(1, lines) * LINE_HEIGHT


def _visible(text: str | None) -> int:
    return len(_COLLAPSED.sub("", text)) if text else 0
