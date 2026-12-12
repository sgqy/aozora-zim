"""Turn an Aozora XHTML/HTML work file into clean UTF-8 HTML parts.

What changes:
- Shift_JIS is decoded the way browsers decode it (WHATWG Shift_JIS = cp932)
  and the result is written as UTF-8;
- JIS X 0213 gaiji images, and gaiji notes that give a code, become the
  characters themselves; so do gaiji described only, when the official gaiji
  dictionary has the very description;
- illustrations and other images are dropped and leave a short text marker;
- scripts, the JavaScript table of contents and card link are removed;
  a static table of contents is built from the heading anchors instead;
- links to other Aozora works are pointed at the matching pages inside the ZIM.

The wording of the text is never changed.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from urllib.parse import urljoin, urlsplit

from lxml import etree
from lxml import html as lhtml

from . import gaiji
from .catalog import colophon_dates
from .config import AOZORA_HOSTS

_XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
_CHARSET = re.compile(rb"""(?:charset|encoding)\s*=\s*["']?([A-Za-z0-9_\-]+)""")
_SJIS_NAMES = {"shift_jis", "shift-jis", "sjis", "x-sjis", "windows-31j", "cp932", "ms932", "ms_kanji"}
_BORING_ALT = re.compile(r"^[（(]?\s*(?:図|挿絵|挿画|写真|図版|画像|illustration)?\s*\d*\s*[）)]?$")
_ASSET_EXT = (".png", ".jpg", ".jpeg", ".gif", ".zip", ".ebk", ".pdf", ".css", ".js", ".lit", ".book")
COLOPHON_ID = "az-colophon"  # the colophon of a work, which the license note on top of the page links to

LinkResolver = Callable[[str], "str | None"]

# Physical CSS in the source becomes logical CSS, so indents (字下げ) and
# bottom alignment (地付き) stay right in vertical writing mode too.
_LOGICAL_STYLE = [
    (re.compile(r"(?<![-\w])margin-left\s*:", re.I), "margin-inline-start:"),
    (re.compile(r"(?<![-\w])margin-right\s*:", re.I), "margin-inline-end:"),
    (re.compile(r"(?<![-\w])padding-left\s*:", re.I), "padding-inline-start:"),
    (re.compile(r"(?<![-\w])padding-right\s*:", re.I), "padding-inline-end:"),
    (re.compile(r"(?<![-\w])text-align\s*:\s*right", re.I), "text-align: end"),
    (re.compile(r"(?<![-\w])text-align\s*:\s*left", re.I), "text-align: start"),
    (re.compile(r"(?<![-\w])width\s*:", re.I), "inline-size:"),
]


def _logical_styles(root: etree._Element) -> None:
    for el in root.iter():
        style = el.get("style") if isinstance(el.tag, str) else None
        if style:
            for pattern, repl in _LOGICAL_STYLE:
                style = pattern.sub(repl, style)
            el.set("style", style)


def sniff_encoding(raw: bytes) -> str:
    m = _CHARSET.search(raw[:2048])
    if m:
        name = m.group(1).decode("ascii", "ignore").lower()
        if name in ("utf-8", "utf8"):
            return "utf-8"
        if name in _SJIS_NAMES:
            return "cp932"
        if name in ("euc-jp", "x-euc-jp"):
            return "euc_jp"
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp932"


def decode(raw: bytes) -> tuple[str, str, int]:
    """Return (text, codec, number of undecodable sequences)."""
    enc = sniff_encoding(raw)
    text = raw.decode(enc, errors="replace")
    return text, enc, text.count("�")


def plain_text(el: etree._Element, skip_notes: bool = False) -> str:
    """Text of an element without ruby readings (and, if asked, without ［＃…］ notes)."""
    out = [el.text or ""]
    for child in el:
        if isinstance(child.tag, str) and child.tag not in ("rt", "rp"):
            if not (skip_notes and "notes" in (child.get("class") or "")):
                out.append(plain_text(child, skip_notes))
        if isinstance(child.tag, str) and child.tag == "br":
            out.append("\n")
        out.append(child.tail or "")
    return "".join(out)


def squeeze(text: str) -> str:
    """Collapse whitespace for the full-text index."""
    text = re.sub(r"[ \t\r\f\v　]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _outer(el: etree._Element | None) -> str:
    if el is None:
        return ""
    return etree.tostring(el, encoding="unicode", method="html", with_tail=False)


def _trim_breaks(el: etree._Element | None) -> None:
    """Drop the <br> runs that Aozora files put at the start and end of a block as spacing."""
    if el is None:
        return
    while len(el) and el[0].tag == "br" and not (el.text or "").strip():
        br = el[0]
        el.text = (el.text or "") + (br.tail or "")  # remove() would drop the text after the <br>
        el.remove(br)
    while len(el) and el[-1].tag == "br" and not (el[-1].tail or "").strip():
        el.remove(el[-1])


def _inner(el: etree._Element) -> str:
    parts = [escape(el.text, quote=False) if el.text else ""]
    parts += [etree.tostring(c, encoding="unicode", method="html", with_tail=True) for c in el]
    return "".join(parts)


@dataclass
class Converted:
    title: str
    head_html: str
    toc: list[tuple[int, str, str]]
    body_html: str
    colophon_html: str
    notes_html: str
    encoding: str
    legacy: bool
    colophon_dates: list[str]
    stats: Counter = field(default_factory=Counter)
    plain: str = ""  # body text for the full-text index: no ruby readings, no notes


def _replace_images(root: etree._Element, stats: Counter) -> None:
    for img in list(root.iter("img")):
        src = img.get("src") or ""
        alt = (img.get("alt") or "").strip()
        cls = img.get("class") or ""
        char = gaiji.from_img_src(src)
        counter = "gaiji_mapped"
        if char is None and ("gaiji" in src or "gaiji" in cls) and alt:
            char = gaiji.from_note(alt)
            if char is None:
                char = gaiji.from_dictionary(alt)
                counter = "gaiji_dict_mapped"
        if char is not None:
            new = lhtml.Element("span", {"class": "gaiji", "title": alt} if alt else {"class": "gaiji"})
            new.text = char
            stats[counter] += 1
        elif "gaiji" in src or "gaiji" in cls:
            new = lhtml.Element("span", {"class": "gaiji-missing"})
            new.text = alt or "※"
            stats["gaiji_unmapped"] += 1
        else:
            new = lhtml.Element("span", {"class": "omitted-image"})
            new.text = "［図版省略］" if _BORING_ALT.match(alt) else f"［図版省略：{alt}］"
            stats["images_dropped"] += 1
        new.tail = img.tail
        parent = img.getparent()
        if parent is not None:
            parent.replace(img, new)


def _replace_gaiji_notes(root: etree._Element, stats: Counter) -> None:
    """Gaiji written as text: ※ and then <span class="notes">［＃…］</span>.

    Aozora writes a gaiji this way when it has no image for it, which is the
    case for characters outside JIS X 0213. When the note gives a code (U+…
    or a JIS X 0213 plane-row-cell), or a description the official gaiji
    dictionary has, the character replaces the mark and the note, as for
    images, and the note stays as its title. Other notes stay in the text,
    marked like the gaiji images that have no character.
    """
    for span in list(root.xpath(_NOTES)):
        note = span.text_content().strip()
        parent = span.getparent()
        prev = span.getprevious()
        before = prev.tail if prev is not None else parent.text if parent is not None else None
        if not (note.startswith("［＃") and note.endswith("］") and before and before.endswith("※")):
            continue
        if prev is not None:
            prev.tail = before[:-1]
        else:
            parent.text = before[:-1]
        tail, span.tail = span.tail, None
        body = note[2:-1]
        char, counter = _note_char(body)
        if char is not None:
            new = lhtml.Element("span", {"class": "gaiji", "title": body})
            new.text = char
            parent.replace(span, new)
        else:
            new = lhtml.Element("span", {"class": "gaiji-missing"})
            new.text = "※"
            parent.replace(span, new)
            new.append(span)
        stats[counter] += 1
        new.tail = tail


_NOTES = '//span[contains(concat(" ", normalize-space(@class), " "), " notes ")]'
_MARKED = "「※」は"  # a note that names its ※: ［＃「※」は「車＋兀」、555-4］
_CONVERTED = {"gaiji", "gaiji-missing", "notes"}


def _classes(el: etree._Element) -> set[str]:
    return set((el.get("class") or "").split()) if isinstance(el.tag, str) else set()


def _note_char(body: str) -> tuple[str | None, str]:
    """The character for the body of a gaiji note, and the counter it goes to."""
    core = body[len(_MARKED):] if body.startswith(_MARKED) else body
    char = gaiji.from_note(core)
    if char is not None:
        return char, "gaiji_notes_mapped"
    char = gaiji.from_dictionary(core)
    return char, "gaiji_dict_mapped" if char is not None else "gaiji_unmapped"


def _gaiji_note(el: etree._Element | None) -> str | None:
    """The body of a note span about a gaiji: it names its ※, or ends with a code
    or the page and line in the source book. None for other elements."""
    if el is None or el.tag != "span" or "notes" not in _classes(el):
        return None
    note = el.text_content().strip()
    if not (note.startswith("［＃") and note.endswith("］")):
        return None
    body = note[2:-1]
    return body if body.startswith(_MARKED) or gaiji.description(body) != body.strip() else None


def _marks(host: etree._Element) -> list[tuple[etree._Element, str, int]]:
    """The ※ marks inside host, in order, as (element, "text" or "tail", offset).
    Readings (rt, rp) and characters converted already are left out."""
    out = []

    def walk(el: etree._Element) -> None:
        out.extend((el, "text", i) for i, ch in enumerate(el.text or "") if ch == "※")
        for child in el:
            if isinstance(child.tag, str) and child.tag not in ("rt", "rp") and not _classes(child) & _CONVERTED:
                walk(child)
            out.extend((child, "tail", i) for i, ch in enumerate(child.tail or "") if ch == "※")

    walk(host)
    return out


def _put(mark: tuple[etree._Element, str, int], new: etree._Element) -> None:
    el, slot, i = mark
    text = getattr(el, slot)
    setattr(el, slot, text[:i] or None)
    new.tail = text[i + 1:] or None
    if slot == "text":
        el.insert(0, new)
    else:
        el.addnext(new)


def _replace_detached_gaiji_notes(root: etree._Element, stats: Counter) -> None:
    """Gaiji inside ruby or emphasis, whose notes follow the element.

    <ruby><rb>※雨※風</rb>…</ruby> is followed by one note for each ※, in
    order: ［＃「にんべん＋孱」、51-3］［＃「にんべん＋愁」、51-3］. A note may
    also name its mark: ［＃「※」は「車＋兀」、555-4］. Each mark becomes its
    character, as above. When the marks and the notes do not pair up one to
    one, nothing changes.
    """
    for span in list(root.xpath(_NOTES)):
        host = span.getprevious()
        if span.getparent() is None or host is None or host.tail or _classes(host) & _CONVERTED:
            continue
        run = []
        el = span
        while (body := _gaiji_note(el)) is not None:
            run.append((el, body))
            if el.tail:
                break
            el = el.getnext()
        marks = _marks(host) if run and isinstance(host.tag, str) else []
        if not run or len(marks) != len(run):
            continue
        for mark, (note, body) in reversed(list(zip(marks, run))):  # from the end: offsets stay valid
            char, counter = _note_char(body)
            if char is not None:
                new = lhtml.Element("span", {"class": "gaiji", "title": body})
                new.text = char
                note.drop_tree()
            else:
                new = lhtml.Element("span", {"class": "gaiji-missing"})
                new.text = "※"
            _put(mark, new)
            stats[counter] += 1


def _rewrite_links(root: etree._Element, page_url: str, resolve: LinkResolver, stats: Counter) -> None:
    for a in list(root.iter("a")):
        href = (a.get("href") or "").strip()
        if not href or href.startswith("#"):
            continue
        if href.lower().startswith("javascript:"):
            a.drop_tag()
            continue
        absolute = urljoin(page_url, href)
        internal = resolve(absolute)
        if internal:
            a.set("href", internal)
            stats["links_internal"] += 1
            continue
        parts = urlsplit(absolute)
        if parts.hostname in AOZORA_HOSTS and parts.path.lower().endswith(_ASSET_EXT):
            a.drop_tag()  # the target is not in the ZIM; keep the link text only
            stats["links_dropped"] += 1
        else:
            a.set("href", absolute)
            rel = (a.get("rel") or "").split()  # e.g. rel="license" on a Creative Commons link
            a.set("rel", " ".join([*rel, "external"]) if "external" not in rel else " ".join(rel))
            stats["links_external"] += 1  # offline it leads nowhere: the style marks it


def _toc(main: etree._Element) -> list[tuple[int, str, str]]:
    items = []
    for anchor in main.xpath('.//a[contains(concat(" ", @class, " "), " midashi_anchor ")][@id]'):
        heading = anchor
        while heading is not None and heading.tag not in ("h1", "h2", "h3", "h4", "h5", "h6"):
            heading = heading.getparent()
        if heading is None:
            continue
        cls = heading.get("class") or ""
        level = 1 if "o-midashi" in cls else 2 if "naka-midashi" in cls else 3
        text = re.sub(r"\s+", " ", plain_text(heading)).strip()
        if text:
            items.append((level, anchor.get("id"), text))
    return items


def _top(el: etree._Element | None, body: etree._Element) -> etree._Element | None:
    """The child of <body> that holds el, or None when el is not in <body>."""
    while el is not None and el.getparent() is not body:
        el = el.getparent()
    return el


def _loose_title(body: etree._Element, main: etree._Element) -> etree._Element | None:
    """Older files have no div.metadata: the title and the author lines are headings right in
    <body>, before the text. Gather them into one, as the newer files have it."""
    top = _top(main, body)
    heads = []
    for el in body:
        if el is top:
            break
        if isinstance(el.tag, str) and el.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            heads.append(el)
    if not heads:
        return None
    meta = lhtml.Element("div", {"class": "metadata"})
    for el in heads:
        meta.append(el)
    if heads[0].tag == "h1" and not heads[0].get("class"):
        heads[0].set("class", "title")
    return meta


def _left_out(body: etree._Element, kept: list[etree._Element | None]) -> int:
    """Parts of <body> with text in them that no part of the page took: the build report counts
    them, so that a new layout of the source files does not lose text unseen."""
    tops = [t for t in (_top(k, body) for k in kept) if t is not None]
    return sum(1 for el in body
               if isinstance(el.tag, str) and not any(el is t for t in tops) and el.text_content().strip())


def convert_work_html(raw: bytes, page_url: str, resolve: LinkResolver) -> Converted:
    text, enc, bad = decode(raw)
    stats: Counter = Counter(decode_errors=bad)
    text = _XML_DECL.sub("", text.replace("\r\n", "\n"), count=1)  # the files have CR+LF line ends
    doc = lhtml.document_fromstring(text)
    title = (doc.findtext(".//title") or "").strip()

    for el in doc.xpath('//script | //noscript | //link | //style | //meta | //*[@id="contents"] | //*[@id="card"]'):
        el.drop_tree()
    etree.strip_tags(doc, etree.Comment)  # e.g. <!--R--> in old files: no text, nothing for the reader
    _replace_images(doc, stats)
    _replace_gaiji_notes(doc, stats)
    _replace_detached_gaiji_notes(doc, stats)
    _rewrite_links(doc, page_url, resolve, stats)
    _logical_styles(doc)

    body = doc.find("body")
    if body is None:
        body = doc
    meta = body.find('.//div[@class="metadata"]')
    main = body.find('.//div[@class="main_text"]')
    biblio = body.find('.//div[@class="bibliographical_information"]')
    notes = body.find('.//div[@class="notation_notes"]')
    # Some newer files, such as the translations of Beatrix Potter, hold the colophon in
    # div.after_text. Next to a colophon of its own it is text after the work: it goes before it.
    after = body.find('.//div[@class="after_text"]')
    if biblio is None and after is not None:
        biblio, after = after, None
        biblio.set("class", "bibliographical_information after_text")
    if meta is None and main is not None:
        meta = _loose_title(body, main)
    if main is not None:
        stats["parts_dropped"] += _left_out(body, [meta, main, after, biblio, notes])
    _trim_breaks(meta)
    _trim_breaks(main)
    if meta is not None:
        # The author and subtitle lines are no headings: the readers' own tables of contents
        # list every heading as a chapter.
        for h in meta.iter("h2", "h3", "h4", "h5", "h6"):
            h.tag = "p"
    if biblio is not None:
        biblio.set("id", COLOPHON_ID)

    if main is not None:
        legacy = False
        toc = _toc(main)
        body_html = _outer(main)
        plain = plain_text(main, skip_notes=True)
    else:
        # Older HTML files have no structure classes: keep the whole body.
        legacy = True
        toc = []
        body_html = f'<div class="main_text legacy">{_inner(body)}</div>'
        plain = plain_text(body, skip_notes=True)

    dates = colophon_dates(plain_text(biblio) if biblio is not None else text)
    return Converted(
        title=title,
        head_html=_outer(meta),
        toc=toc,
        body_html=body_html,
        colophon_html=_outer(after) + _outer(biblio),
        notes_html=_outer(notes),
        encoding=enc,
        legacy=legacy,
        colophon_dates=dates,
        stats=stats,
        plain=squeeze(plain),
    )
