"""Page-level details of the generated site."""

import re
from dataclasses import replace
from pathlib import Path

from test_incremental import make_catalog, make_work

from aozora_zim import build
from aozora_zim.convert import Converted
from aozora_zim.pages import Site, about_page, book_page, conversion_note, external_book_page, index_page

ASSETS = Path(__file__).parents[1] / "src" / "aozora_zim" / "assets"


def _without_comments(code: str) -> str:
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    return re.sub(r"(^|\s)//.*", r"\1", code)


def test_page_titles_tell_same_named_works_apart():
    a = replace(make_work(1), title="門")  # 新字新仮名
    b = replace(make_work(2), title="門", kana_type="旧字旧仮名")
    c = replace(make_work(3), title="門")  # 新字新仮名 as well: only the card number differs
    d = replace(make_work(4), title="こころ")
    cat = make_catalog(a, b, c, d)
    site = Site(cat, {w.id: w for w in (a, b, c, d)}, {}, dict(cat.persons))
    assert site.page_title(a) == "門（夏目漱石、新字新仮名、No.1）"
    assert site.page_title(b) == "門（夏目漱石、旧字旧仮名）"
    assert site.page_title(d) == "こころ（夏目漱石）"


def test_reading_page_is_complete_without_scripts():
    """The page reads as it is; reader.js only adds the tools when it runs."""
    w = make_work(1)
    cat = make_catalog(w)
    site = Site(cat, {w.id: w}, {}, dict(cat.persons))
    conv = Converted(
        title=w.title, head_html='<div class="metadata"><h1 class="title">作品1</h1></div>',
        toc=[(3, "midashi10", "一"), (3, "midashi20", "二")],
        body_html='<div class="main_text"><span class="gaiji" title="※(「言＋墟のつくり」)">譃</span>本文</div>',
        colophon_html='<div class="bibliographical_information">底本：</div>', notes_html="",
        encoding="cp932", legacy=False, colophon_dates=[],
    )
    page = book_page(site, w, "xhtml", conv)
    # Kiwix JS in restricted mode keeps the attributes of <body> but not those of <html>.
    assert '<html lang="ja">' in page and '<body lang="ja" class="reading">' in page
    # Not deferred: the saved settings apply before the page is first drawn.
    assert '<script src="../_/reader.js"></script>' in page
    assert "reader-tools" not in page and "<button" not in page
    assert 'title="※(「言＋墟のつくり」)"' in page  # the gaiji note is still there as a tooltip
    parts = ('class="toc"', 'class="main_text"', 'class="bibliographical_information"', 'class="card"', 'class="conversion"')
    at = [page.index(p) for p in parts]
    assert at == sorted(at)


POLITE = re.compile(r"(?:です|でした|ます|ました|ません|ましょう|ください)(?=[。、）」<\s]|$)")


def test_our_own_text_is_in_plain_form():
    """Page chrome, notes and metadata use だ・である, not です・ます (the works keep their own)."""
    w = replace(make_work(1), copyrighted=True)
    ext = make_work(2)
    cat = make_catalog(w, ext)
    site = Site(cat, {w.id: w}, {ext.id: ext}, dict(cat.persons), build_date="2026-12-12",
                about={"counts": {"included": 1, "copyrighted_included": 1}, "checks": [("ZIM 作成日", "2026-12-12")]},
                licenses={w.id: "CC BY 4.0"})
    conv = Converted(
        title=w.title, head_html="", toc=[], body_html="", colophon_html="", notes_html="",
        encoding="cp932", legacy=False, colophon_dates=[],
        stats={"gaiji_mapped": 2, "gaiji_notes_mapped": 1, "gaiji_dict_mapped": 1, "gaiji_unmapped": 1,
               "images_dropped": 1},
    )
    meta = {}

    class Creator:
        def add_metadata(self, key, value):
            meta[key] = value

    build._metadata(Creator(), build.BuildOptions(Path("."), Path(".")), "2026-12-12", 1, {w.id: "CC BY 4.0"})
    texts = {
        "index": index_page(site),
        "about": about_page(site),
        "note (xhtml)": conversion_note(w, "xhtml", conv, "CC BY 4.0"),
        "note (text)": conversion_note(w, "textzip", conv),
        "external": external_book_page(site, ext),
        "failed": external_book_page(site, ext, failed=True),
        "metadata": meta["LongDescription"],
    }
    for name, text in texts.items():
        text = re.sub(r"<pre class=\"license\">.*?</pre>", "", text, flags=re.S)  # the MIT License itself
        assert not POLITE.findall(text), (name, POLITE.findall(text))


def test_fonts_stay_japanese():
    """Every font the pages ask for is a Japanese one, or a generic family resolved for lang="ja"."""
    css = _without_comments((ASSETS / "style.css").read_text(encoding="utf-8"))
    # system-ui and the like follow the system language and can pick a Chinese font.
    for name in ("system-ui", "-apple-system", "BlinkMacSystemFont", "ui-serif", "ui-sans-serif", "Segoe UI", "Roboto"):
        assert name not in css, name
    stacks = dict(re.findall(r"--(serif|sans):\s*([^;]+);", css))
    assert set(stacks) == {"serif", "sans"}
    assert stacks["serif"].split(",")[-1].strip() == "serif"
    assert stacks["sans"].split(",")[-1].strip() == "sans-serif"
    for stack in stacks.values():
        for family in (f.strip().strip('"') for f in stack.split(",")[:-1]):
            assert not re.search(r"\b(SC|TC|HK|CN|TW|KR)\b|YaHei|JhengHei|Sim(Sun|Hei)|PingFang|Heiti|Songti|Kaiti", family), family
            if family.startswith(("Noto", "Source Han")):
                assert family.endswith("JP"), family
    families = re.findall(r"font-family:\s*([^;}]+)", css)
    assert families and all(f.strip() in ('var(--serif)', 'var(--sans)', '"AZ Yu Gothic"') for f in families), families


def test_reader_script_runs_on_old_engines():
    """ES5 only, and no on* properties: the reader apps set onclick, onscroll and the like themselves."""
    code = _without_comments((ASSETS / "reader.js").read_text(encoding="utf-8"))
    for pattern in (r"=>", r"\blet\s", r"\bconst\s", "`", r"\?\.", r"\?\?", r"\bclass\s", r"\.\.\.", r"\basync\b", r"\bawait\b"):
        assert not re.search(pattern, code), pattern
    assert not re.search(r"\.on[a-z]+\s*=(?!=)", code)


def test_the_code_license_travels_with_the_package():
    """Every ZIM carries the program's CSS and JS, so its about page carries the MIT notice."""
    root = Path(__file__).parents[1]
    shipped = root / "src" / "aozora_zim" / "assets" / "LICENSE.txt"
    assert shipped.read_bytes() == (root / "LICENSE").read_bytes()
