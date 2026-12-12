"""Fetch the legal code of the Creative Commons licences the ZIM may need, and keep only its text.

    uv run python -I scripts/fetch_legalcode.py              # 8 requests, 1.5 s apart
    uv run python -I scripts/fetch_legalcode.py --from DIR   # pages saved before as DIR/<slug>.<lang>.html

CC dedicates the text of its licences, and the notices on those pages, to the
public domain (CC0): see "Legal text (we call this legal code) and Commons
deeds" in https://creativecommons.org/policies/ and the notice on each legal
code page. Its trademarks, logos, fonts and style sheets are not CC0, so none
of them is kept.

What must not change is the legal code as https://creativecommons.org/legal-code-defined/
defines it: the words, the title with its version, the order, the numbering and
the emphasis. The markup may. This script keeps div#legal-code-body in a few
plain elements: headings, paragraphs, lists with their numbering type, and
emphasis (an underlined span becomes <u>, a bold item gets <strong>). Ids get
the language in front, since one page holds the Japanese and the English text.
Whitespace collapses as a browser collapses it. The script stops when the text
it keeps differs from the text of the page in anything but whitespace.

Writes src/aozora_zim/data/legalcode/<slug>.<lang>.html and sources.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import httpx
from lxml import etree, html

from aozora_zim import __version__
from aozora_zim.config import HOMEPAGE
from aozora_zim.legalcode import TEXTS

OUT = Path(__file__).resolve().parents[1] / "src" / "aozora_zim" / "data" / "legalcode"

DROP = {"script", "style", "noscript", "iframe", "img", "svg", "button", "form", "input", "select", "textarea",
        "template", "object", "embed", "link", "meta", "picture", "video", "audio", "canvas"}
KEEP = {"h2", "h3", "h4", "p", "ol", "ul", "li", "strong", "em", "b", "i", "u", "a", "br", "div", "dl", "dt", "dd",
        "blockquote", "sup", "sub"}
BLOCKS = {"h2", "h3", "h4", "p", "ol", "ul", "li", "div", "dl", "dt", "dd", "blockquote"}
ID = re.compile(r"[A-Za-z][\w-]*")
CC_URL = re.compile(r"https://creativecommons\.org/[\w./#-]*")
WS = re.compile(r"[ \t\r\n\f]+")  # not U+3000, the ideographic space, which is part of the text


def clean(body: html.HtmlElement, lang: str) -> str:
    for el in list(body.iter()):
        if not isinstance(el.tag, str) or el.tag in DROP:  # comments, scripts and the like
            el.drop_tree()
    for el in list(body.iter()):
        style = el.get("style", "").replace(" ", "")
        if el.tag == "span" and "text-decoration:underline" in style:
            el.tag = "u"
        already = (len(el) == 1 and el[0].tag in ("strong", "b")  # the item is all in <strong> already
                   and not (el.text or "").strip() and not (el[0].tail or "").strip())
        if el.tag == "li" and "font-weight:bold" in style and not already:
            strong = etree.SubElement(el, "strong")
            strong.text, el.text = el.text, None
            for child in list(el)[:-1]:
                strong.append(child)
        if el is not body and (el.tag not in KEEP or (el.tag == "div" and "fineprint" not in el.get("class", ""))):
            el.drop_tag()
            continue
        keep = {}
        if el.tag == "ol" and el.get("type") in ("1", "a", "A", "i", "I"):
            keep["type"] = el.get("type")
        if el.tag == "ol" and (el.get("start") or "").isdigit():
            keep["start"] = el.get("start")
        if el.tag == "div" and el is not body:
            keep["class"] = "fineprint"
        if ID.fullmatch(el.get("id") or "") and el is not body:
            keep["id"] = f"{lang}-{el.get('id')}"
        if el.tag == "a":
            href = el.get("href") or ""
            if href.startswith("#") and ID.fullmatch(href[1:]):
                keep["href"] = f"#{lang}-{href[1:]}"
            elif CC_URL.fullmatch(href):
                keep["href"], keep["rel"] = href, "external"
            else:
                el.drop_tag()
                continue
        el.attrib.clear()
        el.attrib.update(keep)
    # whitespace as a browser shows it: runs become one space, none at the edges of a block
    for el in body.iter():
        if el.text:
            el.text = WS.sub(" ", el.text)
            if el.tag in BLOCKS:
                el.text = el.text.lstrip(" ")
        if el.tail is not None:
            el.tail = WS.sub(" ", el.tail)
        if el.tag in BLOCKS and el is not body:
            if el.tail is not None and not el.tail.strip():
                el.tail = "\n"  # between blocks: a line break keeps the file readable
            last = el[-1] if len(el) else None
            if last is not None and last.tail:
                last.tail = last.tail.rstrip(" ") if last.tail.strip() else ("\n" if last.tag in BLOCKS else "")
            elif last is None and el.text:
                el.text = el.text.rstrip(" ")
    out = (body.text or "").lstrip() + "".join(html.tostring(child, encoding="unicode") for child in body)
    return out.strip() + "\n"


def words(fragment: str) -> str:
    return re.sub(r"\s+", "", html.fragment_fromstring(fragment, create_parent="div").text_content())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="saved", type=Path, help="read pages saved before instead of downloading them")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sources = {}
    client = httpx.Client(timeout=60, follow_redirects=True,
                          headers={"User-Agent": f"aozora-zim/{__version__} (+{HOMEPAGE})"})
    for t in TEXTS.values():
        for lang, url in t.urls.items():
            name = f"{t.slug}.{lang}"
            if a.saved:
                path = a.saved / f"{name}.html"
                raw = path.read_bytes()
                retrieved = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).date().isoformat()
            else:
                time.sleep(1.5)
                r = client.get(url)
                r.raise_for_status()
                raw, retrieved = r.content, dt.datetime.now(dt.timezone.utc).date().isoformat()
            page = html.fromstring(raw)
            body = page.get_element_by_id("legal-code-body", None)
            if body is None:
                sys.exit(f"{url}: no div#legal-code-body")
            before = re.sub(r"\s+", "", body.text_content())
            fragment = clean(body, lang)
            if words(fragment) != before:
                sys.exit(f"{url}: the kept text differs from the page")
            (OUT / f"{name}.html").write_text(fragment, encoding="utf-8", newline="\n")
            sources[name] = {"url": url, "retrieved": retrieved, "sha256": hashlib.sha256(raw).hexdigest()}
            print(f"{name}: {len(fragment):,} bytes", file=sys.stderr)
    (OUT / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                      newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
