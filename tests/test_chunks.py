"""The text of a long work in chunks that the browser lays out only near the window."""

import re

from lxml import etree
from lxml import html as lhtml

from aozora_zim import chunks
from aozora_zim.convert import Converted
from aozora_zim.pages import Site, book_page
from test_incremental import make_catalog, make_work

PLAIN = "　" + "あ" * 300 + "<br>\n"
WRAPPER = 100  # <div class="az-chunk" style="..."></div>
RUBY = "　<ruby><rb>漢</rb><rp>（</rp><rt>かん</rt><rp>）</rp></ruby>" + "あ" * 300 + "<br>\n"


def _text(lines: list[str]) -> str:
    return '<div class="main_text">' + "".join(lines) + "</div>"


def _html(el) -> str:
    return etree.tostring(el, encoding="unicode", method="html", with_tail=False)


def _unwrapped(html: str) -> str:
    main = lhtml.fragment_fromstring(html)
    for chunk in main.find_class("az-chunk"):
        chunk.drop_tag()
    return _html(main)


def _first_line(chunk) -> list:
    """The elements of the first line of a chunk."""
    line = []
    for el in chunk:
        if el.tag == "br":
            break
        line.append(el)
    return line


def test_a_short_text_stays_whole():
    body = _text([PLAIN] * 100)  # about 30,000 characters
    assert chunks.chunk_text(body) == body


def test_without_the_chunks_the_text_is_the_same():
    body = _text([PLAIN] * 400)
    out = chunks.chunk_text(body)
    main = lhtml.fragment_fromstring(out)
    found = main.find_class("az-chunk")
    assert len(found) >= 3
    assert _unwrapped(out) == body
    kids = list(main)
    # the text before the first chunk and after the last stays outside them
    assert kids[0].tag == "br" and kids[kids.index(found[0]) - 1].tag == "br"
    assert kids[-1].get("class") != "az-chunk"
    for chunk in found:
        assert chunk.getparent() is main
        assert chunk[-1].tag == "br" and chunk[-1].tail is None  # a chunk ends at a line break
        assert re.fullmatch(r"--az-size:\d+\.\dem", chunk.get("style"))
        assert chunks.CHUNK <= len(_html(chunk)) <= 2 * chunks.CHUNK + len(PLAIN) + WRAPPER


def test_a_chunk_starts_where_no_ruby_rises_above_the_line():
    lines = [PLAIN if i % 7 == 0 else RUBY for i in range(400)]
    found = lhtml.fragment_fromstring(chunks.chunk_text(_text(lines))).find_class("az-chunk")
    assert found
    for chunk in found:
        assert not any(el.tag == "ruby" for el in _first_line(chunk))


def test_without_such_a_place_a_chunk_ends_at_twice_the_size():
    body = _text([RUBY] * 400)
    out = chunks.chunk_text(body)
    found = lhtml.fragment_fromstring(out).find_class("az-chunk")
    assert found and _unwrapped(out) == body
    assert all(len(_html(c)) <= 2 * chunks.CHUNK + len(RUBY) + WRAPPER for c in found)


def test_no_chunk_ends_in_a_line_with_marks_below_it():
    after = '　<em class="sesame_dot_after">傍点</em>' + "あ" * 300 + "<br>\n"
    out = chunks.chunk_text(_text([after if i % 2 else PLAIN for i in range(400)]))
    found = lhtml.fragment_fromstring(out).find_class("az-chunk")
    assert found
    for chunk in found:
        brs = [i for i, el in enumerate(chunk) if el.tag == "br"]
        last_line = chunk[brs[-2] + 1 : brs[-1]] if len(brs) > 1 else chunk[: brs[-1]]
        assert not any(e.get("class", "").endswith("_after") for el in last_line for e in el.iter())


def test_no_chunk_ends_beside_a_floating_heading():
    heading = '<div class="jisage_2"><h4 class="mado-naka-midashi">一</h4></div>\n'
    lines = [heading + PLAIN if i % 5 == 0 else PLAIN for i in range(400)]
    main = lhtml.fragment_fromstring(chunks.chunk_text(_text(lines)))
    assert main.find_class("az-chunk")
    since = chunks.FLOAT_LINES + 1
    for el in main.iter():
        if "mado-naka-midashi" in (el.get("class") or ""):
            since = 0
        elif el.tag == "br":
            since += 1
            parent = el.getparent()
            if parent.get("class") == "az-chunk" and el is parent[-1]:
                assert since > chunks.FLOAT_LINES


def test_a_text_the_parser_would_change_stays_whole():
    body = _text([PLAIN.replace("<br>", "<br />")] * 400)  # lxml writes <br>
    assert chunks.chunk_text(body) == body


def test_the_estimate_counts_wrapped_lines():
    run = lhtml.fragment_fromstring("<div>" + "あ" * 64 + "<br>" + "い" * 10 + "<br><br><ruby>漢<rt>かんじ</rt></ruby></div>")
    # two lines of 32, one short line, an empty line, and a line with one character (the reading takes none)
    assert chunks.estimate(run.text, list(run)) == 5 * chunks.LINE_HEIGHT


def test_the_page_of_a_long_work_has_chunks():
    w = make_work(1)
    cat = make_catalog(w)
    site = Site(cat, {w.id: w}, {}, dict(cat.persons))
    conv = Converted(
        title=w.title, head_html="", toc=[], body_html=_text([PLAIN] * 400), colophon_html="", notes_html="",
        encoding="utf-8", legacy=False, colophon_dates=[],
    )
    assert 'class="az-chunk"' in book_page(site, w, "xhtml", conv)
