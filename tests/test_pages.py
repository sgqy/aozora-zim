"""Page-level details of the generated site."""

from dataclasses import replace
from pathlib import Path

from test_incremental import make_catalog, make_work

from aozora_zim.pages import Site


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


def test_the_code_license_travels_with_the_package():
    """Every ZIM carries the program's CSS and JS, so its about page carries the MIT notice."""
    root = Path(__file__).parents[1]
    shipped = root / "src" / "aozora_zim" / "assets" / "LICENSE.txt"
    assert shipped.read_bytes() == (root / "LICENSE").read_bytes()
