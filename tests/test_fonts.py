"""The embedded fonts: cut down to the characters of the pages, notices kept, same bytes every time."""

import io

from fontTools.ttLib import TTFont

from aozora_zim import fonts


def test_subset_keeps_only_the_characters_and_the_notices(tiny_font):
    src = tiny_font
    data = fonts.subset(src, 400, "aあ")
    assert data[:4] == b"wOF2"
    font = TTFont(io.BytesIO(data))
    assert set(font.getBestCmap()) == {ord("a"), ord("あ")}
    assert font["name"].getDebugName(0) == "(c) the tests"
    assert fonts.subset(src, 400, "aあ") == data  # a rebuild gives the same ZIM


def test_subsets_are_cut_once_per_set_of_characters(tmp_path, monkeypatch, tiny_font):
    src = tiny_font
    calls = []

    def counting(path, weight, chars):
        calls.append(chars)
        return b"wOF2" + chars.encode()

    monkeypatch.setattr(fonts, "subset", counting)
    originals = {s.role: src for s in fonts.SOURCES}
    first = fonts.subsets(originals, "字a", tmp_path / "cache")
    again = fonts.subsets(originals, "a字a", tmp_path / "cache")
    assert first == again and len(calls) == len(fonts.SOURCES)
    fonts.subsets(originals, "aあ", tmp_path / "cache")
    assert len(calls) == 2 * len(fonts.SOURCES)
    assert len(list((tmp_path / "cache").glob("*.woff2"))) == len(fonts.SOURCES)  # the old copies are gone


def test_font_faces_try_the_installed_noto_first():
    css = fonts.font_face_css()
    for src in fonts.SOURCES:
        rule = next(line for line in css.splitlines() if f'"{src.family}"' in line)
        assert rule.index('local("') < rule.index(f'url("fonts/{src.role}.woff2")')
        assert all(f'local("{name}")' in rule for name in src.local)
    assert "SIL Open Font License" in fonts.license_text()
