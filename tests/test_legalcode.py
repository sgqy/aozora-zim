"""The licence texts in the ZIM: CC's legal code in plain markup, one page for each licence a build needs."""

import re
from dataclasses import replace

from lxml import html
from test_incremental import make_catalog, make_work

from aozora_zim import legalcode
from aozora_zim.pages import Site, about_page, legal_page, rights_note

TAGS = {"h2", "h3", "h4", "p", "ol", "ul", "li", "strong", "em", "b", "i", "u", "a", "br", "div", "dl", "dt", "dd",
        "blockquote", "sup", "sub"}


def test_texts_keep_the_words_in_plain_markup():
    """No style, script or image of creativecommons.org; numbering, emphasis and links within the text stay."""
    for t in legalcode.TEXTS.values():
        for lang in t.urls:
            root = html.fragment_fromstring(legalcode.text(t.slug, lang), create_parent="div")
            ids = {el.get("id") for el in root.iter() if el.get("id")}
            for el in root.iter():
                if el is root:
                    continue
                assert el.tag in TAGS, (t.slug, lang, el.tag)
                assert set(el.attrib) <= {"id", "type", "start", "class", "href", "rel"}, (t.slug, lang, el.attrib)
                assert el.get("id", f"{lang}-").startswith(f"{lang}-")  # two languages on one page
                href = el.get("href")
                if href and href.startswith("#"):
                    assert href[1:] in ids, (t.slug, lang, href)
                elif href:
                    assert href.startswith("https://creativecommons.org/") and el.get("rel") == "external"
            title = root.find("h2").text_content()
            assert re.search(r"\d\.\d", title), title  # the title with its version
            assert root.find(".//ol") is not None


def test_a_build_has_pages_for_the_licences_it_uses():
    w = replace(make_work(1), copyrighted=True)
    cat = make_catalog(w)
    site = Site(cat, {w.id: w}, {}, dict(cat.persons), licenses={w.id: ("by", "CC BY 2.1 JP")},
                legal=legalcode.pages_for({"CC BY 2.1 JP", "CC BY-NC 4.0", legalcode.CATALOG_LICENSE}))
    # no text of the non-free licences: those works have no link to one
    assert site.legal == {"CC BY 2.1 JP": "license/by-2.1-jp", "CC BY 4.0": "license/by-4.0"}
    assert 'href="../license/by-2.1-jp"' in rights_note(site, w)
    about = about_page(site)
    assert '<a href="license/by-2.1-jp">CC BY 2.1 JP</a>' in about  # the terms of the works
    assert '<a href="license/by-4.0">CC BY 4.0</a>' in about  # the catalog data

    page = legal_page(site, "CC BY 4.0")
    assert page.index('<section class="legalcode" lang="ja">') < page.index('<section class="legalcode" lang="en">')
    assert "表示 4.0 国際" in page and "Attribution 4.0 International" in page
    assert page.count('id="az-main"') == 1 and '<h1>CC BY 4.0</h1>' in page
    assert not re.findall(r'<a href="https?://[^"]*"(?! rel="external")', page)
    only_ja = legal_page(site, "CC BY 2.1 JP")
    assert 'lang="en"' not in only_ja and "原文" not in only_ja  # there is no English text of a JP port
