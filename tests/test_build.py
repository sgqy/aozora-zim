"""End to end without the network: a two-work mirror in, a ZIM out, read back with libzim."""

import csv
import io
import json
import os
import shutil
import zipfile
from pathlib import Path

from libzim.reader import Archive
from libzim.suggestion import SuggestionSearcher

from aozora_zim import fonts
from aozora_zim.build import BuildOptions, build
from aozora_zim.config import CSV_PATH, OLD_BASE
from aozora_zim.mirror import Mirror

FIXTURES = Path(__file__).parent / "fixtures"
TEXT_URL = f"{OLD_BASE}cards/000081/files/99999_ruby_1.zip"
TEXT = """てすとの話
宮沢賢治

-------------------------------------------------------
【テキスト中に現れる記号について】

《》：ルビ
-------------------------------------------------------

［＃２字下げ］一
空の｜青《あお》さ［＃「空の」に傍点］を書いた試験用の文章です。

底本：「試験用全集」試験書房
2026年1月1日作成
"""


def make_mirror(root: Path) -> None:
    """The real catalog row of 〔雨ニモマケズ〕 with its XHTML, plus a made-up work that only has a text zip."""
    mirror = Mirror(root / "mirror")
    text = (FIXTURES / "catalog_45630.csv").read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    extra = dict(rows[0])
    extra.update({"作品ID": "099999", "作品名": "てすとの話", "作品名読み": "てすとのはなし", "ソート用読み": "てすとのはなし",
                  "図書カードURL": f"{OLD_BASE}cards/000081/card99999.html",
                  "XHTML/HTMLファイルURL": "", "テキストファイルURL": TEXT_URL})
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows([rows[0], extra])
    index = io.BytesIO()
    with zipfile.ZipFile(index, "w") as zf:
        zf.writestr("list_person_all_extended_utf8.csv", out.getvalue().encode("utf-8-sig"))
    mirror.write(OLD_BASE + CSV_PATH, index.getvalue())
    mirror.write(rows[0]["XHTML/HTMLファイルURL"], (FIXTURES / "45630_23908.html").read_bytes())
    textzip = io.BytesIO()
    with zipfile.ZipFile(textzip, "w") as zf:
        zf.writestr("99999_ruby.txt", TEXT.replace("\n", "\r\n").encode("cp932"))
    mirror.write(TEXT_URL, textzip.getvalue())


def test_build_writes_a_readable_zim(tmp_path, monkeypatch, tiny_font):
    work = tmp_path / "work"
    make_mirror(work)
    monkeypatch.setattr(fonts, "fetch", lambda cache: {s.role: tiny_font for s in fonts.SOURCES})
    report = build(BuildOptions(work_dir=work, out_dir=tmp_path / "out", workers=1, date="2026-12-12"))

    assert report["failures"] == []
    assert report["counts"]["included"] == 2
    assert Path(report["zim"]).name == "aozorabunko_ja_all_nopic_2026-12.zim"
    saved = json.loads(Path(report["zim"]).with_suffix(".report.json").read_text(encoding="utf-8"))
    assert saved["inputs"] == report["inputs"]

    zim = Archive(Path(report["zim"]))
    assert zim.get_metadata("Language").decode() == "jpn"
    assert zim.main_entry.get_item().path == "index"
    poem = bytes(zim.get_entry_by_path("book/45630").get_item().content).decode("utf-8")
    assert "雨ニモマケズ" in poem
    story = bytes(zim.get_entry_by_path("book/99999").get_item().content).decode("utf-8")
    assert "<ruby><rb>青</rb><rp>（</rp><rt>あお</rt><rp>）</rp></ruby>" in story
    assert '<em class="sesame_dot">空の</em>' in story
    assert "［＃" not in story
    titles = SuggestionSearcher(zim).suggest("てすと")
    assert "book/99999" in list(titles.get_results(0, 10))

    css = bytes(zim.get_entry_by_path("_/style.css").get_item().content).decode("utf-8")
    assert css.index('url("fonts/serif.woff2")') < css.index("--serif:")
    for role in ("serif", "sans"):
        item = zim.get_entry_by_path(f"_/fonts/{role}.woff2").get_item()
        assert item.mimetype == "font/woff2" and bytes(item.content)[:4] == b"wOF2"
    assert "SIL OPEN FONT LICENSE" in bytes(zim.get_entry_by_path("_/fonts/OFL.txt").get_item().content).decode()
    legal = bytes(zim.get_entry_by_path("license/by-4.0").get_item().content).decode("utf-8")
    assert "表示 4.0 国際" in legal and "Attribution 4.0 International" in legal

    keep = os.environ.get("AOZORA_ZIM_TEST_OUT")  # the CI runs zimcheck on this file
    if keep:
        Path(keep).mkdir(parents=True, exist_ok=True)
        shutil.copy(report["zim"], keep)
