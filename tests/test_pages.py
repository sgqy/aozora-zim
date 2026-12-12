"""Page-level details of the generated site."""

import re
from dataclasses import replace
from pathlib import Path

from test_incremental import make_catalog, make_work

from aozora_zim import build
from aozora_zim.convert import Converted
from aozora_zim.pages import (
    Site,
    about_page,
    book_page,
    conversion_note,
    external_book_page,
    index_page,
    legal_page,
    rights_note,
    work_item,
)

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


def _converted(w, colophon='<div class="bibliographical_information" id="az-colophon">底本：</div>'):
    return Converted(
        title=w.title, head_html='<div class="metadata"><h1 class="title">作品</h1><p class="author">夏目漱石</p></div>',
        toc=[(3, "midashi10", "一"), (3, "midashi20", "二")], body_html='<div class="main_text">本文</div>',
        colophon_html=colophon, notes_html="", encoding="utf-8", legacy=False, colophon_dates=[],
    )


def test_terms_of_a_work_show_on_top_and_in_colour():
    """A work that is not free to use carries its terms under the title, and a class for its colours
    (docs/reading.md); public domain and CC0 keep the plain page."""
    free, cc0, by, sa, private, nc = (replace(make_work(i), copyrighted=i > 1) for i in range(1, 7))
    cat = make_catalog(free, cc0, by, sa, private, nc)
    site = Site(cat, {w.id: w for w in cat.works.values()}, {}, dict(cat.persons),
                licenses={cc0.id: ("cc0", "CC0 1.0"), by.id: ("by", "CC BY 2.1 JP"), sa.id: ("by-sa", "CC BY-SA 4.0")},
                restricted={private.id: "", nc.id: "CC BY-NC 4.0"}, legal={"CC BY 2.1 JP": "license/by-2.1-jp"})

    def page(w, **kw):
        return book_page(site, w, "xhtml", _converted(w, **kw))

    for w in (free, cc0):
        assert '<body lang="ja" class="reading">' in page(w) and 'class="rights' not in page(w)
    for w in (by, sa):
        assert '<body lang="ja" class="reading lic-by">' in page(w)
    for w in (private, nc):
        assert '<body lang="ja" class="reading lic-private">' in page(w)
    shown = page(by)
    # right under the title and above the table of contents: no need to scroll to the colophon
    note = '<p class="rights" role="note"><strong>CC BY 2.1 JP</strong>'
    assert shown.index('class="metadata"') < shown.index(note) < shown.index('class="toc"')
    # the licence itself is in the ZIM, and the colophon of the work says the same in its own words
    assert '（<a href="../license/by-2.1-jp">ライセンスの全文</a>・<a href="#az-colophon">底本情報の注記</a>）' in shown
    assert "ライセンスの全文" not in page(sa)  # no text of that licence in this ZIM
    assert '<span class="rights-badge">CC BY</span>' in shown
    assert "同じライセンスで公開" in page(sa) and "同じライセンスで公開" not in shown
    assert "<strong>著作権あり</strong>" in page(private) and "私的使用" in page(private)
    assert "<strong>CC BY-NC 4.0</strong>" in page(nc)
    assert "#az-colophon" not in page(by, colophon="")  # an old file without a colophon of its own
    assert "あり（著作権者が CC0 1.0 で権利を放棄している）" in page(cc0)
    # the lists of works say the same
    assert '<span class="tag lic-by">CC BY</span>' in work_item(site, by, 1)
    assert '<span class="tag lic-by">CC BY-SA</span>' in work_item(site, sa, 1)
    assert '<span class="tag lic-private">著作権あり</span>' in work_item(site, nc, 1)
    assert "lic-" not in work_item(site, free, 1) + work_item(site, cc0, 1)


def test_pages_have_landmarks_and_mark_links_out():
    """Screen readers find the parts of a page by landmark; Kiwix for Android leaves role="navigation"
    out of its read-aloud. Links out of the ZIM need a network and say so."""
    w, ext = make_work(1), make_work(2)
    cat = make_catalog(w, ext)
    site = Site(cat, {w.id: w}, {ext.id: ext}, dict(cat.persons), build_date="2026-12-13",
                about={"counts": {"included": 1}, "checks": []})
    reading = book_page(site, w, "xhtml", _converted(w))
    assert '<nav class="crumbs" role="navigation" aria-label="現在地"><a class="skip" href="#az-main">' in reading
    assert '<nav class="global" role="navigation" aria-label="索引">' in reading
    assert '<nav class="toc" role="navigation" aria-label="目次">' in reading
    assert '<article class="book" id="az-main" role="main">' in reading
    assert '<th scope="row">' in reading and "<th>" not in reading
    pages = [reading, index_page(site), about_page(site), external_book_page(site, ext)]
    for page in pages:
        assert page.count('id="az-main"') == 1
        assert '<meta name="color-scheme" content="light dark">' in page
        assert not re.findall(r'<a href="https?://[^"]*"(?! rel="external")', page)
    assert '<h2 id="rights">' in about_page(site)


POLITE = re.compile(r"(?:です|でした|ます|ました|ません|ましょう|ください)(?=[。、）」<\s]|$)")


def test_our_own_text_is_in_plain_form():
    """Page chrome, notes and metadata use だ・である, not です・ます (the works keep their own)."""
    w = replace(make_work(1), copyrighted=True)
    ext = make_work(2)
    pv = replace(make_work(3), copyrighted=True)
    cat = make_catalog(w, ext, pv)
    site = Site(cat, {w.id: w, pv.id: pv}, {ext.id: ext}, dict(cat.persons), build_date="2026-12-12",
                about={"counts": {"included": 1, "copyrighted_included": 1}, "snapshot": "2026-12-10"},
                licenses={w.id: ("by", "CC BY 4.0")}, restricted={pv.id: ""}, fonts=["Noto Serif JP"])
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

    build._metadata(Creator(), build.BuildOptions(Path("."), Path(".")), "2026-12-12", 1, {w.id: ("by", "CC BY 4.0")})
    texts = {
        "index": index_page(site),
        "about": about_page(site),
        "note (xhtml)": conversion_note(w, "xhtml"),
        "note (text)": conversion_note(w, "textzip"),
        "external": external_book_page(site, ext),
        "rights (cc by)": rights_note(site, w),
        "rights (private)": rights_note(site, pv),
        "card (private)": book_page(site, pv, "xhtml", conv),
        "failed": external_book_page(site, ext, failed=True),
        "metadata": meta["LongDescription"],
        # the page of a licence, without the licence itself
        "licence": re.sub(r'<section class="legalcode".*?</section>', "", legal_page(site, "CC BY 4.0"), flags=re.S),
    }
    for name, text in texts.items():
        text = re.sub(r"<pre class=\"license\">.*?</pre>", "", text, flags=re.S)  # the licences themselves
        assert not POLITE.findall(text), (name, POLITE.findall(text))


def test_fonts_stay_japanese():
    """Every font the pages ask for is a Japanese one, or a generic family resolved for lang="ja"."""
    css = _without_comments((ASSETS / "style.css").read_text(encoding="utf-8"))
    # system-ui and the like follow the system language and can pick a Chinese font.
    for name in ("system-ui", "-apple-system", "BlinkMacSystemFont", "ui-serif", "ui-sans-serif", "Segoe UI", "Roboto"):
        assert name not in css, name
    stacks = dict(re.findall(r"--(serif|sans|text-sans):\s*([^;]+);", css))
    assert set(stacks) == {"serif", "sans", "text-sans"}
    assert stacks["serif"].split(",")[-1].strip() == "serif"
    assert stacks["sans"].split(",")[-1].strip() == stacks["text-sans"].split(",")[-1].strip() == "sans-serif"
    # The embedded fonts come last before the generic family, and only for the reading text: a system
    # with Japanese fonts of its own keeps them, and a page without reading text loads no font file.
    assert [f.strip() for f in stacks["serif"].split(",")[-2:]] == ['"AZ Serif"', "serif"]
    assert [f.strip() for f in stacks["text-sans"].split(",")[-2:]] == ['"AZ Sans"', "sans-serif"]
    assert stacks["text-sans"].replace(', "AZ Sans"', "") == stacks["sans"] and "AZ " not in stacks["sans"].replace("AZ Yu", "")
    for stack in stacks.values():
        for family in (f.strip().strip('"') for f in stack.split(",")[:-1]):
            assert not re.search(r"\b(SC|TC|HK|CN|TW|KR)\b|YaHei|JhengHei|Sim(Sun|Hei)|PingFang|Heiti|Songti|Kaiti", family), family
            if family.startswith(("Noto", "Source Han")):
                assert family.endswith("JP"), family
    families = re.findall(r"font-family:\s*([^;}]+)", css)
    assert families and all(f.strip() in ('var(--serif)', 'var(--sans)', 'var(--text-sans)', '"AZ Yu Gothic"')
                            for f in families), families


def _rgba(value: str) -> tuple[tuple[float, ...], float]:
    value = value.strip()
    if value.startswith("#"):
        h = value[1:] if len(value) == 7 else "".join(c * 2 for c in value[1:])
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)), 1.0
    m = re.fullmatch(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", value)
    return tuple(int(m[i]) / 255 for i in (1, 2, 3)), float(m[4])


def _over(base: str, tint: str) -> tuple[float, ...]:
    (b, _), (t, a) = _rgba(base), _rgba(tint)
    return tuple(bc * (1 - a) + tc * a for bc, tc in zip(b, t))


def _contrast(fg: str, bg: tuple[float, ...]) -> float:
    def luminance(rgb):
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    hi, lo = sorted((luminance(_rgba(fg)[0]), luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _palettes() -> dict[str, dict[str, str]]:
    css = _without_comments((ASSETS / "style.css").read_text(encoding="utf-8"))
    blocks = {"light": ":root", "sepia": "html.az-sepia", "dark (system)": "html:not(.az-light):not(.az-sepia)",
              "dark (chosen)": "html.az-dark"}
    found = {}
    for name, selector in blocks.items():
        body = re.search(re.escape(selector) + r"\s*\{([^{}]*)\}", css)[1]  # the first one: :root comes first
        found[name] = {k: v.strip() for k, v in re.findall(r"(--[\w-]+):\s*([^;]+);", body)
                       if k not in ("--serif", "--sans", "--text-sans", "--tint")}
    return found


def test_palettes_agree_and_keep_their_contrast():
    """The dark palette is written twice (style.css); every palette names the same colours, and every
    text colour reaches 4.5:1 on each background it can sit on: the plain page and panels, and the
    tinted panels of a work with terms (its header and the note under its title)."""
    p = _palettes()
    assert p["dark (system)"] == p["dark (chosen)"]
    assert set(p["light"]) == set(p["sepia"]) == set(p["dark (chosen)"])
    for name, c in p.items():
        plain = [_rgba(c["--bg"])[0], _rgba(c["--panel"])[0]]
        by, pv = _over(c["--panel"], c["--by-tint"]), _over(c["--panel"], c["--pv-tint"])
        for bg in plain + [by, pv]:
            for role in ("--fg", "--muted", "--accent", "--warn"):
                assert _contrast(c[role], bg) >= 4.5, (name, role, bg)
        # the tags in the lists of works sit on the plain page, the badge and the note on the tinted panel
        for text, line, tinted in (("--by-text", "--by-line", by), ("--pv-text", "--pv-line", pv)):
            assert all(_contrast(c[text], bg) >= 4.5 for bg in plain + [tinted]), (name, text)
            assert all(_contrast(c[line], bg) >= 3 for bg in plain + [tinted]), (name, line)
    js = (ASSETS / "reader.js").read_text(encoding="utf-8")
    css = (ASSETS / "style.css").read_text(encoding="utf-8")
    for theme in ("light", "sepia", "dark"):
        assert f'["{theme}", ' in js and f"html.az-{theme}" in css


def _media_of(css: str, needle: str) -> list[list[str]]:
    """The @media conditions around each rule of css that contains needle."""
    found, stack, start = [], [], 0
    for i, ch in enumerate(css):
        if ch == "{":
            stack.append(css[start:i].strip())
            start = i + 1
        elif ch == "}":
            if needle in css[start:i]:
                found.append([s for s in stack if s.startswith("@media")])
            stack.pop()
            start = i + 1
    return found


def test_the_screen_aids_stay_off_paper():
    """Chunks laid out only near the window, and a header that stays in view, are for screens:
    a printout lays out the whole text and has the header once, at the top."""
    css = _without_comments((ASSETS / "style.css").read_text(encoding="utf-8"))
    for needle in ("content-visibility", "position: sticky"):
        found = _media_of(css, needle)
        assert found and all(any(m.startswith("@media screen") for m in media) for media in found), needle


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
