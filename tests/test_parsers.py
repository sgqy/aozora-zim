import io
import json
import re
import zipfile
from importlib import resources
from pathlib import Path

from aozora_zim import gaiji, kana
from aozora_zim.aozoratext import convert_text_zip
from aozora_zim.catalog import (
    cc_license,
    colophon_dates,
    colophon_lag,
    parse_card_page,
    parse_person_page,
    parse_top,
    parse_whatsnew,
)
from aozora_zim.convert import convert_work_html

FIX = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


# gaiji -----------------------------------------------------------------------
def test_jisx0213_planes_and_sequences():
    assert gaiji.jisx0213(2, 86, 78) == "䕃"
    assert gaiji.jisx0213(1, 4, 87) == "か゚"  # two code points
    assert gaiji.jisx0213(2, 1, 1) == "\U00020089"  # outside the BMP
    assert gaiji.jisx0213(3, 1, 1) is None
    # Python's decoder gives ⦅ ⦆ here; the Project X0213 table and the gaiji dictionary give ｟ ｠
    assert gaiji.jisx0213(1, 2, 54) == "｟" and gaiji.jisx0213(1, 2, 55) == "｠"


def test_gaiji_description():
    assert gaiji.description("※［＃「てへん＋劣」、第3水準1-84-77］") == "「てへん＋劣」"
    assert gaiji.description("※(「車＋兀」、176-8)") == "「車＋兀」"
    assert gaiji.description("「雨かんむり／彗」、U+4A2E、164-下-18") == "「雨かんむり／彗」"
    assert gaiji.description("感嘆符三つ") == "感嘆符三つ"
    # a description may hold the code of another character: only the end is cut
    assert (gaiji.description("「馬＋「柳の本字、第4水準2-14-72」のつくり」、U+99F5、ページ数-行数")
            == "「馬＋「柳の本字、第4水準2-14-72」のつくり」")


def test_gaiji_from_dictionary_takes_exact_descriptions_only():
    assert gaiji.from_dictionary("「車＋兀」、176-8") == "軏"
    assert gaiji.from_dictionary("※(「石＋龍」、12-3)") == "礲"  # an image's alt
    assert gaiji.from_dictionary("8分の1、62-10") == "⅛"
    assert gaiji.from_dictionary("「てへん＋覃」、U+64A2、188-4") is None  # the code decides: from_note()
    assert gaiji.from_dictionary("「目＋來」、12-3") is None  # the dictionary gives two characters for it
    assert gaiji.from_dictionary("「漱」の「欠」が「攵」、1-2") is None  # it says 「欠」に代えて「攵」: close is not enough
    assert gaiji.from_dictionary("濁点付き小書き平仮名か、293-12") is None


def test_gaiji_table_names_its_source():
    data = json.loads(resources.files("aozora_zim").joinpath("data", "gaiji_descriptions.json").read_text(encoding="utf-8"))
    assert data["count"] == len(data["entries"]) > 8000
    assert data["source"]["url"].startswith("https://www.aozora.gr.jp/") and data["source"]["terms"]
    assert re.fullmatch(r"[0-9a-f]{64}", data["source"]["sha256"])
    assert re.fullmatch(r"[0-9a-f]{40}", data["extracted_by"]["commit"])
    assert not set(data["ambiguous"]) & set(data["entries"])


def test_gaiji_from_img_and_note():
    assert gaiji.from_img_src("../../../gaiji/1-92/1-92-39.png") == "蹰"
    assert gaiji.from_img_src("fig1234_01.png") is None
    assert gaiji.from_img_src("../../../gaiji0213/149/2_88_74.gif") == gaiji.jisx0213(2, 88, 74)
    assert gaiji.from_note("「てへん＋劣」、第3水準1-84-77") == "挘"
    assert gaiji.from_note("「口＋世」、U+546D、ページ数-行数") == "呭"
    assert gaiji.from_note("「底本では」、78-12") is None


# kana ------------------------------------------------------------------------
def test_kana_rows_and_letters():
    assert kana.row_of("なつめ") == ("na", "な行")
    assert kana.row_of("ゔぇるぬ") == ("a", "あ行")
    assert kana.row_of("ガリバー") == ("ka", "か行")
    assert kana.row_of("abc") == kana.OTHER
    assert kana.letter_slug("がっこう") == ("ka", "か")
    assert kana.letter_slug("ぴあの") == ("hi", "ひ")


# index pages -----------------------------------------------------------------
def test_top_page_counts():
    top = parse_top(read("top.html"))
    assert (top.total, top.public_domain, top.copyrighted) == (17840, 17352, 488)
    assert top.latest == "08月20日"
    renewal = parse_top(read("top_renewal.html"))
    assert renewal.total == 17840 and renewal.latest == "2026-08-20"


def test_whatsnew():
    entries = parse_whatsnew(read("whatsnew1.html"))
    assert len(entries) == 50
    assert (entries[0].date, entries[0].person_id, entries[0].work_id, entries[0].title) == (
        "2026-08-20", 1569, 61517, "ホノルル")


def test_person_page():
    person = parse_person_page(read("person148.html"))
    bio = person["fields"]["人物について"]
    assert bio["text"].startswith("慶応3年1月5日")
    assert "wikipedia" in bio["wikipedia"] and bio["wikipedia_title"] == "夏目漱石"
    assert 789 in person["published_work_ids"]


def test_person_cell_with_only_a_wikipedia_link():
    cell = (
        '<tr><td class="header">人物について：</td><td><a href="http://ja.wikipedia.org/" target="_blank">'
        '<img src="../images/wikipedia_logo_rounded.png" alt="wikipediaアイコン"></a>「<a href="http://ja.wikipedia.org/wiki/'
        '%E3%83%9D%E3%82%BF%E3%83%BC" target="_blank">ビアトリクス・ポター</a>」</td></tr>'
    )
    bio = parse_person_page(cell)["fields"]["人物について"]
    assert bio["text"] == "" and bio["wikipedia_title"] == "ビアトリクス・ポター"


def test_card_page():
    card = parse_card_page(read("card789.html"))
    assert card["fields"]["作品について"]["text"].startswith("明治38（1905）年1月")
    files = {f["href"].rsplit("/", 1)[-1]: f for f in card["files"]}
    assert set(files) == {"789_ruby_5639.zip", "789.ebk", "789_14547.html"}
    assert files["789_14547.html"]["last"] == "2018-02-05"


def test_colophon_dates_ignore_source_dates():
    text = "底本：「全集」筑摩書房<br />1997（平成9）年7月30日初版第1刷発行<br />2006年7月26日作成<br />2019年1月21日修正"
    assert colophon_dates(text) == ["2006-07-26", "2019-01-21"]


def test_cc_license_from_the_colophon():
    potter = (
        "底本：「Tale of Peter Rabbit」\n※この翻訳は「クリエイティブ・コモンズ 表示 2.1 日本 ライセンス」"
        "（http://creativecommons.org/licenses/by/2.1/jp/）によって公開されています。\n翻訳者：大久保ゆう"
    )
    assert cc_license(potter) == ("by", "CC BY 2.1 JP")
    assert cc_license("底本：…\nクリエイティブ・コモンズ 表示-非営利-継承 4.0 国際") == ("by-nc-sa", "CC BY-NC-SA 4.0")
    assert cc_license("底本：…\nクリエイティブ・コモンズ 表示 2.1 日本 ライセンス") == ("by", "CC BY 2.1 JP")
    # the page of the license is no jurisdiction: "de" of deed.ja, "le" of legalcode
    assert cc_license("底本：…\nhttps://creativecommons.org/licenses/by/4.0/deed.ja") == ("by", "CC BY 4.0")
    assert cc_license("底本：…\nhttps://creativecommons.org/licenses/by-sa/4.0/legalcode") == ("by-sa", "CC BY-SA 4.0")
    assert cc_license("底本：…\nhttp://creativecommons.org/licenses/by-nc-nd/2.1/jp/deed.ja") == ("by-nc-nd", "CC BY-NC-ND 2.1 JP")
    assert cc_license("底本：…\nhttps://creativecommons.org/publicdomain/zero/1.0/") == ("cc0", "CC0 1.0")
    assert cc_license("底本：「全集」筑摩書房\n2006年7月26日作成") is None


def test_colophon_lag_tolerates_the_usual_gap_before_publication():
    assert colophon_lag("2004-02-28", ["2004-02-27"]) is None  # made one day, up the next
    assert colophon_lag("2013-01-02", ["2012-12-06"]) is None
    assert colophon_lag("2002-08-26", ["2002-04-27"]) == 121
    assert colophon_lag("2025-07-28", ["2028-07-28"]) == -1096  # a typo in the colophon (work 58564)
    assert colophon_lag("2025-07-28", []) is None and colophon_lag(None, ["2025-07-28"]) is None


# conversion ------------------------------------------------------------------
def test_convert_xhtml():
    raw = (FIX / "45630_23908.html").read_bytes()
    conv = convert_work_html(raw, "https://www.aozora.gr.jp/cards/000081/files/45630_23908.html", lambda u: None)
    assert conv.encoding == "cp932"
    assert conv.stats["gaiji_mapped"] == 1 and conv.stats["decode_errors"] == 0
    assert '<span class="gaiji"' in conv.body_html and "䕃" in conv.body_html
    assert "<img" not in conv.body_html and "<script" not in conv.body_html
    assert conv.colophon_dates == ["2006-07-26", "2019-01-21"]
    assert "青空文庫作成ファイル" in conv.colophon_html
    assert "野原ノ松ノ林ノ䕃ノ" in conv.plain  # gaiji is part of the searchable text
    assert "ママ" not in conv.plain  # notes are not indexed


def test_convert_gaiji_notes_written_as_text():
    """Outside JIS X 0213 Aozora writes ※［＃…］ as text; a note with a code becomes the character."""
    page = (
        '<?xml version="1.0" encoding="Shift_JIS"?><html><head><title>t</title></head><body><div class="main_text">'
        '<h3 class="naka-midashi"><a class="midashi_anchor" id="midashi10">二※<span class="notes">［＃「魚＋東」、U+9BDF、191-14］</span></a></h3>'
        '日月相※<span class="notes">［＃「てへん＋覃」、U+64A2、188-4］</span>持する。'
        '洞※<span class="notes">［＃濁点付き小書き平仮名か、293-12］</span>峠。'
        '岩※<span class="notes">［＃「車＋兀」、176-8］</span>と'
        '<img src="../../../gaiji/others/0001.png" alt="※(「石＋龍」、12-3)" class="gaiji" />。'
        '猫<span class="notes">［＃「猫」に傍点］</span>。</div></body></html>'
    ).encode("cp932")
    conv = convert_work_html(page, "https://www.aozora.gr.jp/cards/000081/files/1_2.html", lambda u: None)
    assert '相<span class="gaiji" title="「てへん＋覃」、U+64A2、188-4">撢</span>持' in conv.body_html
    assert '洞<span class="gaiji-missing">※<span class="notes">［＃濁点付き小書き平仮名か、293-12］</span></span>峠' in conv.body_html
    assert '岩<span class="gaiji" title="「車＋兀」、176-8">軏</span>と' in conv.body_html  # by the dictionary
    assert '<span class="gaiji" title="※(「石＋龍」、12-3)">礲</span>。' in conv.body_html
    assert '猫<span class="notes">［＃「猫」に傍点］</span>' in conv.body_html  # not a gaiji: no ※
    assert conv.stats["gaiji_notes_mapped"] == 2 and conv.stats["gaiji_unmapped"] == 1
    assert conv.stats["gaiji_dict_mapped"] == 2
    assert conv.toc == [(2, "midashi10", "二鯟")]
    assert "日月相撢持する。" in conv.plain and "293-12" not in conv.plain


def test_convert_gaiji_notes_after_ruby_and_emphasis():
    """A gaiji in ruby or 傍点 leaves its ※ there; its note follows the element, one note per ※."""
    page = (
        '<?xml version="1.0" encoding="Shift_JIS"?><html><head><title>t</title></head><body><div class="main_text">'
        '<ruby><rb>※</rb><rp>（</rp><rt>げつ</rt><rp>）</rp></ruby><span class="notes">［＃「車＋兀」、555-3］</span>たり。'
        '<ruby><rb><img src="../../../gaiji/2-89/2-89-65.png" alt="※(「車＋兒」、第4水準2-89-65)" class="gaiji" />※</rb>'
        '<rp>（</rp><rt>げいげつ</rt><rp>）</rp></ruby><span class="notes">［＃「※」は「車＋兀」、555-4］</span>たる。'
        '<ruby><rb>※雨※風</rb><rp>（</rp><rt>せんうしゅうふう</rt><rp>）</rp></ruby>'
        '<span class="notes">［＃「にんべん＋孱」、51-3］</span><span class="notes">［＃「にんべん＋愁」、51-3］</span>か。'
        '<strong class="SESAME_DOT">大※</strong><span class="notes">［＃「郷－即のへん」、232-1］</span>だけ。'
        '<ruby><rb>※※</rb><rp>（</rp><rt>ふたつ</rt><rp>）</rp></ruby><span class="notes">［＃「車＋兀」、1-2］</span>まで。'
        "</div></body></html>"
    ).encode("cp932")
    conv = convert_work_html(page, "https://www.aozora.gr.jp/cards/000081/files/1_2.html", lambda u: None)
    body = conv.body_html
    assert '<rb><span class="gaiji" title="「車＋兀」、555-3">軏</span></rb>' in body
    assert ('<span class="gaiji" title="※(「車＋兒」、第4水準2-89-65)">輗</span>'
            '<span class="gaiji" title="「※」は「車＋兀」、555-4">軏</span></rb>') in body
    assert ('<rb><span class="gaiji" title="「にんべん＋孱」、51-3">僝</span>雨'
            '<span class="gaiji" title="「にんべん＋愁」、51-3">僽</span>風</rb>') in body
    assert '大<span class="gaiji" title="「郷－即のへん」、232-1">\U00028675</span></strong>だけ' in body
    assert "555-3］" not in body and "555-4］" not in body and "51-3］" not in body and "232-1］" not in body
    # two marks and one note do not pair up: left as they are
    assert '<rb>※※</rb>' in body and '<span class="notes">［＃「車＋兀」、1-2］</span>まで' in body
    assert conv.stats["gaiji_dict_mapped"] == 5 and conv.stats["gaiji_mapped"] == 1
    assert "軏たり。輗軏たる。僝雨僽風か。" in conv.plain


def test_convert_rewrites_physical_styles_and_links():
    page = (
        '<?xml version="1.0" encoding="Shift_JIS"?><html><head><title>t</title></head><body>'
        '<div class="main_text"><div class="jisage_2" style="margin-left: 2em">字下げ</div>'
        '<a href="../../000148/card789.html">猫</a> <a href="fig.png"><img src="fig.png" alt="（図）" /></a>'
        "</div></body></html>"
    ).encode("cp932")
    conv = convert_work_html(page, "https://www.aozora.gr.jp/cards/000081/files/1_2.html",
                             lambda u: "../book/789" if u.endswith("card789.html") else None)
    assert "margin-inline-start: 2em" in conv.body_html
    assert 'href="../book/789"' in conv.body_html
    assert "［図版省略］" in conv.body_html and "fig.png" not in conv.body_html


def test_convert_marks_links_out_and_keeps_headings_for_the_text():
    """Native tables of contents list every heading: the author lines become paragraphs. The colophon
    gets an id for the note on top of the page, and links out of the ZIM are marked."""
    page = (
        '<?xml version="1.0" encoding="Shift_JIS"?><html><head><title>t</title></head><body>'
        '<div class="metadata"><h1 class="title">猫</h1><h2 class="subtitle">副題</h2><h2 class="author">夏目漱石</h2></div>'
        '<div class="main_text"><a href="https://example.org/a">外</a></div>'
        '<div class="bibliographical_information">底本：</div></body></html>'
    ).encode("cp932")
    conv = convert_work_html(page, "https://www.aozora.gr.jp/cards/000081/files/1_2.html", lambda u: None)
    assert '<p class="subtitle">副題</p><p class="author">夏目漱石</p>' in conv.head_html and "<h2" not in conv.head_html
    assert '<div class="bibliographical_information" id="az-colophon">' in conv.colophon_html
    assert '<a href="https://example.org/a" rel="external">外</a>' in conv.body_html


def test_convert_keeps_colophons_and_titles_of_other_layouts():
    """Some files hold the colophon in div.after_text (the Potter translations, with their CC license),
    older ones put the title and author straight into <body>. Nothing with text goes unseen."""
    after = (
        '<?xml version="1.0" encoding="Shift_JIS"?><html><head><title>t</title></head><body>'
        '<div class="metadata"><h1 class="title">あなうさ</h1></div><div class="main_text">本文</div>'
        '<div class="after_text"><hr /><br />翻訳の底本：…<br />'
        '<a rel="license" href="http://creativecommons.org/licenses/by/2.1/jp/">CC</a></div>'
        '<div class="notation_notes">表記について</div><div class="mystery">何か</div></body></html>'
    ).encode("cp932")
    conv = convert_work_html(after, "https://www.aozora.gr.jp/cards/001505/files/1_2.html", lambda u: None)
    assert conv.colophon_html.startswith('<div class="bibliographical_information after_text" id="az-colophon">')
    assert "翻訳の底本" in conv.colophon_html and 'rel="license external"' in conv.colophon_html
    assert conv.stats["parts_dropped"] == 1  # div.mystery

    both = after.replace(b'<div class="notation_notes">', '<div class="bibliographical_information">底本：</div><div class="notation_notes">'.encode())
    conv = convert_work_html(both, "https://www.aozora.gr.jp/cards/001505/files/1_2.html", lambda u: None)
    assert conv.colophon_html.index('class="after_text"') < conv.colophon_html.index('id="az-colophon"')

    loose = (
        '<?xml version="1.0" encoding="Shift_JIS"?><html><head><title>t</title></head><body>'
        '<h1>坊っちゃん</h1><h2>夏目漱石</h2><div class="main_text">本文</div>'
        '<div class="bibliographical_information">底本：</div></body></html>'
    ).encode("cp932")
    conv = convert_work_html(loose, "https://www.aozora.gr.jp/cards/000148/files/1_2.html", lambda u: None)
    assert conv.head_html == '<div class="metadata"><h1 class="title">坊っちゃん</h1><p>夏目漱石</p></div>'
    assert conv.stats["parts_dropped"] == 0


def test_text_zip_conversion():
    text = (
        "銀河の話\r\n宮沢賢治\r\n\r\n"
        "-------------------------------------------------------\r\n【テキスト中に現れる記号について】\r\n"
        "《》：ルビ\r\n-------------------------------------------------------\r\n\r\n"
        "一番｜獰悪《どうあく》な種族で、林※［＃「てへん＋劣」、第3水準1-84-77］の中。\r\n"
        "岩※［＃「車＋兀」、176-8］の上。\r\n"
        "［＃改ページ］\r\n\r\n底本：「全集」\r\n2005年1月1日作成\r\n"
    ).encode("cp932")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x.txt", text)
    conv = convert_text_zip(buf.getvalue())  # made into the official page first, then converted as one
    assert conv.title == "宮沢賢治 銀河の話"  # the <title> of an official page
    assert conv.head_html == '<div class="metadata">\n<h1 class="title">銀河の話</h1>\n<p class="author">宮沢賢治</p>\n</div>'
    assert 'id="az-colophon"' in conv.colophon_html
    assert "<ruby><rb>獰悪</rb><rp>（</rp><rt>どうあく</rt>" in conv.body_html
    assert '林<span class="gaiji" title="※(「てへん＋劣」、第3水準1-84-77)">挘</span>の中' in conv.body_html
    assert '岩<span class="gaiji" title="「車＋兀」、176-8">軏</span>の上' in conv.body_html
    assert conv.stats["gaiji_mapped"] == 1 and conv.stats["gaiji_dict_mapped"] == 1
    assert '<span class="notes">［＃改ページ］</span>' in conv.body_html  # kept, as on the official pages
    assert "記号について" not in conv.body_html and "\r" not in conv.body_html
    assert conv.colophon_dates == ["2005-01-01"]
    assert conv.stats["text_warnings"] == 0
    assert "一番獰悪な種族で、林挘の中。" in conv.plain and "岩軏の上。" in conv.plain


def test_text_zip_layout_notes():
    text = (
        "ねこのはなし\r\n\r\n"
        "［＃ここから２字下げ］\r\nネコちゃんぬくぬく\r\n［＃ここで字下げ終わり］\r\n"
        "［＃地から２字上げ］古い歌より\r\n［＃３字下げ］一\r\n"
        "おおきな　ねこ［＃「ねこ」に傍点］です。\r\n［＃本文終わり］\r\n\r\n底本：「Tale」\r\n"
    ).encode("cp932")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x.txt", text)
    body = convert_text_zip(buf.getvalue()).body_html
    assert '<div class="jisage_2" style="margin-inline-start: 2em">\nネコちゃんぬくぬく<br>\n</div>' in body
    assert '<div class="chitsuki_2" style="text-align: end; margin-inline-end: 2em">古い歌より</div>' in body
    assert '<div class="jisage_3" style="margin-inline-start: 3em">一</div>' in body
    assert '<em class="sesame_dot">ねこ</em>です。' in body
    assert "傍点" not in body and "本文終わり" not in body and "［＃" not in body
