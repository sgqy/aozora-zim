"""Turn an Aozora XHTML/HTML work file into clean UTF-8 HTML parts.

What changes:
- Shift_JIS is decoded the way browsers decode it (WHATWG Shift_JIS = cp932)
  and the result is written as UTF-8;
- JIS X 0213 gaiji images become the characters themselves;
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
        if char is None and ("gaiji" in src or "gaiji" in cls) and alt:
            char = gaiji.from_note(alt)
        if char is not None:
            new = lhtml.Element("span", {"class": "gaiji", "title": alt} if alt else {"class": "gaiji"})
            new.text = char
            stats["gaiji_mapped"] += 1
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
            stats["links_external"] += 1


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


def convert_work_html(raw: bytes, page_url: str, resolve: LinkResolver) -> Converted:
    text, enc, bad = decode(raw)
    stats: Counter = Counter(decode_errors=bad)
    text = _XML_DECL.sub("", text, count=1)
    doc = lhtml.document_fromstring(text)
    title = (doc.findtext(".//title") or "").strip()

    for el in doc.xpath('//script | //noscript | //link | //style | //meta | //*[@id="contents"] | //*[@id="card"]'):
        el.drop_tree()
    etree.strip_tags(doc, etree.Comment)  # e.g. <!--R--> in old files: no text, nothing for the reader
    _replace_images(doc, stats)
    _rewrite_links(doc, page_url, resolve, stats)
    _logical_styles(doc)

    body = doc.find("body")
    if body is None:
        body = doc
    meta = body.find('.//div[@class="metadata"]')
    main = body.find('.//div[@class="main_text"]')
    biblio = body.find('.//div[@class="bibliographical_information"]')
    notes = body.find('.//div[@class="notation_notes"]')
    _trim_breaks(meta)
    _trim_breaks(main)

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
        colophon_html=_outer(biblio),
        notes_html=_outer(notes),
        encoding=enc,
        legacy=legacy,
        colophon_dates=dates,
        stats=stats,
        plain=squeeze(plain),
    )
